# Third-party components

GlideWren's MIT license covers its original source. The following components are obtained separately and keep their own licenses.

| Component | Use | Upstream |
| --- | --- | --- |
| Qt / PySide6 | Local interface | [Qt for Python licensing](https://doc.qt.io/qtforpython-6/licenses.html) |
| whisper.cpp v1.8.2 | Local transcription engine | [MIT](https://github.com/ggml-org/whisper.cpp/blob/v1.8.2/LICENSE) |
| Whisper base multilingual Q5_1 | Speech weights | [Model source](https://huggingface.co/ggerganov/whisper.cpp) |
| tessdata_fast | English and Hindi OCR data | [Apache 2.0](https://github.com/tesseract-ocr/tessdata_fast/blob/main/LICENSE) |
| Qwen | Optional local inference | [Ollama model library](https://ollama.com/library) |
| MCP Python SDK | Client protocol | [Python SDK](https://github.com/modelcontextprotocol/python-sdk) |

Cargo.lock records the compiled Rust dependencies. The media helper pins source revisions and verifies model data before use. No model weights or third-party binaries are committed here.
