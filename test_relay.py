"""Check server state independently from the device's outstanding work."""
import json
import unittest

import relay


class RelayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = relay.build()
        cls.cases = {item['id']: item for item in cls.report['cases']}

    def test_snapshot(self):
        self.assertEqual(json.loads(relay.ARTIFACT.read_bytes()), self.report)

    def test_same_input_for_all_policies(self):
        def stream(p):
            return [(r['seq'], r['at'], r['label']) for r in p['events']]
        first = stream(self.cases['clean']['fifo'])
        for case in self.cases.values():
            for mode in ('fifo', 'priority'):
                self.assertEqual(stream(case[mode]), first)

    def test_distinct_destinations_and_clock(self):
        for case in self.cases.values():
            for mode in ('fifo', 'priority'):
                p = case[mode]
                with self.subTest(case=case['id'], mode=mode):
                    self.assertEqual(p['received'] + p['missing'], self.report['total'])
                    self.assertEqual(p['missing'], p['expired'] + p['evicted'])
                    self.assertEqual(p['received'], p['on_time'] + p['late'])
                    self.assertEqual(p['on_time'], p['review_on_time'] + p['ordinary_on_time'])
                    self.assertEqual(sum(x['attempts'] for x in p['events']),
                                     p['received'] + p['duplicates'])
                    self.assertEqual(p['timeline'][-1]['queue'], 0)
                    for state in p['timeline']:
                        arrived = sum(x['first'] is not None and x['first'] <= state['t']
                                      for x in p['events'])
                        self.assertEqual(state['received'], arrived)
                        self.assertLessEqual(state['queue'], case['capacity'])
                    for msg in p['events']:
                        if msg['first'] is None:
                            self.assertIsNone(msg['delay'])
                            self.assertIn(msg['status'], ('evicted', 'expired'))
                        else:
                            self.assertTrue(p['timeline'][msg['first']]['online'])
                            self.assertGreaterEqual(msg['delay'], 0)
                            self.assertEqual(msg['first'] - msg['at'], msg['delay'])
                            self.assertEqual(msg['status'] == 'on_time', msg['delay'] <= 5)

    def test_outage_boundaries(self):
        run = self.cases['outage']['fifo']
        slots = run['timeline']
        self.assertEqual([x['t'] for x in slots if not x['online']], list(range(12, 32)))
        self.assertEqual([x['received'] for x in slots[12:32]], [12] * 20)
        self.assertEqual(slots[31]['queue'], 20)
        self.assertEqual(slots[32]['queue'], 19)
        self.assertEqual([m['first'] for m in run['events'][12:16]], [32, 32, 33, 33])
        self.assertEqual((run['received'], run['on_time']), (72, 43))

    def test_priority_harms_an_ordinary_event_on_the_boundary(self):
        run = self.cases['outage']
        old, new = run['fifo'], run['priority']
        self.assertEqual((old['review_on_time'], new['review_on_time']), (7, 9))
        self.assertEqual((old['ordinary_on_time'], new['ordinary_on_time']), (36, 35))
        capture = [(a['seq'], a['delay'], b['delay']) for a, b in
                   zip(old['events'], new['events']) if a['status'] != b['status']]
        self.assertEqual(capture, [(31, 11, 3), (37, 8, 0), (42, 5, 6)])

    def test_confirmation_loss_does_not_reset_clock(self):
        run = self.cases['ack']['fifo']
        self.assertEqual((run['duplicates'], run['received'], run['on_time']), (6, 72, 72))
        self.assertEqual((run['events'][6]['attempts'], run['events'][6]['delay']), (2, 0))
        self.assertEqual((run['timeline'][6]['queue'], run['timeline'][6]['received']), (1, 7))

    def test_last_event_ack_requires_draining(self):
        run = relay.simulate(['review'] * 7, scenario='ack')
        self.assertEqual(run['finished_s'], 7)
        self.assertEqual(run['received'], 7)
        self.assertEqual(run['timeline'][-1]['queue'], 0)
        self.assertEqual(run['duplicates'], 1)

    def test_expiry_is_strict_and_missing_has_no_delay(self):
        run = self.cases['limited']['fifo']
        self.assertEqual((run['evicted'], run['expired'], run['received']), (8, 4, 60))
        self.assertEqual([row['status'] for row in run['events'][12:24]],
                         ['evicted'] * 8 + ['expired'] * 4)
        self.assertEqual(run['events'][24]['delay'], 8)

    def test_session_and_device_isolation(self):
        cloud = relay.Receiver()
        for device, session in [('a', 'first'), ('b', 'first'), ('a', 'second')]:
            event = relay.Message(device, session, 1, 3, 'walk')
            cloud.receive(event, 4)
            cloud.receive(event, 10)
            self.assertEqual(cloud.entries[event.key][1], 4)
        self.assertEqual((len(cloud.entries), cloud.duplicates), (3, 3))

    def test_same_key_cannot_change_data(self):
        cloud = relay.Receiver()
        original = relay.Message('a', 'run', 1, 1, 'walk')
        cloud.receive(original, 2)
        with self.assertRaises(ValueError):
            cloud.receive(relay.Message('a', 'run', 1, 1, 'review'), 3)
        self.assertEqual(cloud.entries[original.key], (original, 2))
        self.assertEqual(cloud.duplicates, 0)

    def test_reject_time_travel(self):
        with self.assertRaises(ValueError):
            relay.Receiver().receive(relay.Message('a', 'session', 1, 1, 'walk'), 0)

    def test_adapter_accepts_iterable_and_rejects_bad_input(self):
        data = relay.simulate(iter(['walk', 'review']), scenario='clean')
        self.assertEqual(data['review_on_time'], 1)
        for value in ([], 'walk', [None], [1], [' '], ['a' * 33], ['walk\n']):
            with self.subTest(value=value), self.assertRaises(ValueError):
                relay.simulate(value)
        for invalid in (dict(scenario='fast'), dict(policy='later'), dict(session='')):
            with self.assertRaises(ValueError):
                relay.simulate(['walk'], **invalid)


if __name__ == '__main__':
    unittest.main()
