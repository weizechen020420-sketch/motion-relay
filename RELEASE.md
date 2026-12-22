# Can the next shift resume a release?

A teammate sees all five filenames and wants to continue. One file gained a newline. [Compare the snapshots](release.html) and inspect the decision before uploading anything. This is an AI-assisted engineering rehearsal using public project files and simulated ZIPs, commit IDs and faults.

## Reproduce offline

From the project root with Python 3.9+ and Node 20+ for the interface test, run

```sh
python3 -B release_demo.py --check
python3 -B -m unittest -v test_release_check test_release_demo
```

The demo creates temporary ZIPs, reads them back with the real checker and deletes them. Three snapshots match the data, code and report stages. Four must stop due to a missing dependency, one extra newline, an unexpected file or a stale revision. Open release.html without a server. It replays the results and explains the injected faults. The checker itself never prints unfamiliar filenames.

## Check a separate export

Use a trusted local copy of the checker and a reviewed plan created before distribution. The plan is a JSON array of full file manifests ordered by stage. Each maps a repository-relative path to its lowercase SHA-256 hex digest. A stage can add files or change bytes. It must retain all earlier paths and must differ from every other stage. A deletion requires a new plan. There is no partial match.

Here is a minimal example with a successful check and a deliberate failure. Run it in a disposable copy from the repository root.

```sh
python3 -B - <<'PY'
import hashlib, json, tempfile, zipfile
from pathlib import Path
from release_check import check
sha = "a" * 40
content = Path("neural.json").read_bytes()
plan = [{"neural.json": hashlib.sha256(content).hexdigest()}]
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "source.zip"
    for suffix in (b"", b"\n"):
        with zipfile.ZipFile(path, "w") as z:
            z.comment = sha.encode()
            z.writestr("demo-main/neural.json", content + suffix)
        try:
            print(check(path, sha, plan))
        except ValueError:
            print("HOLD")
PY
```

Expected output is 0 then HOLD. For a real review, obtain a source ZIP of a specific commit, confirm its full lowercase ID independently in the intended repository and compare it against the current branch immediately before acting.

```sh
python3 -B release_check.py source.zip "$OBSERVED_SHA" plan.json
```

Exit 0 prints the exact zero-based stage. Exit 2 means stop and investigate. The ZIP needs a single root, regular files, stored or deflated entries and a 40-character commit ID in its comment. Limits are 1,000 entries and 16 MiB declared uncompressed. The checker reads without extraction. It compares exported paths and bytes only. A ZIP comment is editable. No claim is made about origin, file modes, branch history, current permissions or changes after download. Never trust a plan supplied by the archive under review. Review separate branch changes and use a publication method that rejects a changed base.

## 中文上手

打开演示点“中文”。先选“完整交付”，再选“多了一个换行”。文件数都为五，只有前者匹配。再对比“代码齐全”和“漏传依赖”，两个快照都有四个文件，但缺的文件不同。遇到暂停就先核对改动，保留其他人的工作。页面只回放模拟结果，不能登录、上传或证明远端状态。
