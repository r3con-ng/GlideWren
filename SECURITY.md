# Trust boundaries

GlideWren runs under the signed-in desktop user. Use trusted code and a trusted account. It is not an isolation layer against a malicious process running as you.

- The Rust broker opens project paths with Linux openat2 and refuses symlink and mount traversal. File changes use staged replacement with conflict checks before saving and a read-back afterward. These checks cannot prevent every competing write. Avoid simultaneous editors and keep backups. Replacement preserves ordinary mode bits, but extended attributes, ownership details and ACLs may change. Undo history is memory-only, limited to ten changes and lost on folder switch or exit.
- The local desktop holds the approval token. The broker trusts its calling process. No model or MCP operation can submit a write. Keep secrets out of selected folders. Search results, diffs, file contents and test output can be sensitive.
- Bubblewrap runs an approved Python unittest recipe with a temporary snapshot, read-only /usr, fresh namespaces, no host home or desktop bus and no external network. The process has a time limit and output cap. If sandbox setup fails, there is no fallback to host execution. Do not use this as a malware sandbox. The Python test harness cannot prove that a malicious test suite reported its results honestly.
- A local activity database retains up to 200 operation categories, results and times under the XDG state directory. File contents and screenshots are excluded. Short microphone recordings use temporary files until transcription ends. A crash can leave temporary files. Local model providers and MCP clients have independent retention policies.
- Stop clears pending approvals and the preview, terminates capture and requests job cancellation. A local model request already in progress may finish. Its late answer is discarded. A committed write or external effect is never rolled back implicitly.

Please report suspected security issues privately to the maintainer. Do not include file contents, account credentials, access tokens or personal screenshots in public issues.
