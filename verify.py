"""Reproduce all standard-library report generators in this checkout."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
REPORTS = ("relay", "receiver", "restart", "lease_demo", "guard_demo",
           "handoff_demo", "receipt_demo", "triage_demo", "live_demo",
           "wire_demo", "ordered_demo", "gap_demo", "session_demo", "marker_demo",
           "fleet_demo", "arrival_demo", "progress_demo", "incident_demo", "brief_demo", "mix_demo",
           "capacity_demo", "range_demo", "forecast_demo", "mount_demo", "shift_replay", "regression_demo", "release_demo", "fair_demo", "timeline_demo", "order_demo", "backup_demo", "tour")


def main():
    for name in REPORTS:
        subprocess.run([sys.executable, "-B", name + ".py", "--check"],
                       cwd=ROOT, check=True, timeout=120)
    print(f"PASS | {len(REPORTS)} report checks")


if __name__ == "__main__":
    main()
