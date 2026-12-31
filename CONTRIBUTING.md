# Contributing to Linux HiSTB

Use Git branches and short imperative English subjects such as `rescue: validate the manifest before staging payloads`. Explain the motivation, safety impact and verification. Sign your own contributions with `git commit -s` under the [Developer Certificate of Origin](https://developercertificate.org/). Preserve third-party license notices and authorship.

Run `bash scripts/install_hooks.sh` once per BSP clone. Keep credentials, board identifiers, raw logs and personalized output outside Git. Follow Linux style for C and provide annotations and docstrings for Python. Use Bash on the host and POSIX sh in the rescue image. The gate uses clang-format 18, Linux checkpatch, Ruff 0.12.12, ShellCheck 0.9 and shfmt 3.8.

Run `make BOARD=<board> check` and a clean build before sending changes. Keep file-backed tests isolated from block devices. Describe hardware results separately. Submit kernel, firmware and driver changes in their own repositories and update the lock with the reviewed commit and tree. Document ABI changes and add regression tests for every layout or recovery change.
