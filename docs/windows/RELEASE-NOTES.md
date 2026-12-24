Ocean for Windows, built from this repository.

**Download `Ocean-windows-x64-setup.exe` and run it.** It is not signed: Windows SmartScreen says "unknown publisher" the first time (More info, then Run anyway). `Ocean-windows-x64.msi` is the same install without the setup wrapper. `SHA256SUMS` lists both.

Install and test guide (Hebrew): `docs/windows/INSTALL.he.md` in this repository.

What this build adds to upstream Freefall 0.3.0:

- **Drive mode** (the real mouse and keyboard, after typed consent on every run), the Yes/No box for steps that need a confirmation, and keys read from the Windows user environment, from partham20's fork.
- **Local models to download.** Type `download` in the Ocean window: current local models that take images (Gemma 4, Qwen 3.5, Ministral 3 and others), with download size and rough memory need, downloaded through Ollama without a terminal.
- **API key settings.** Type `keys` in the Ocean window and paste each provider's key (OpenRouter, OpenAI, Anthropic, Gemini, DeepSeek). Keys are kept in Windows Credential Manager, not in a file; environment variables still work as a fallback.
- **An app window.** The Start menu entry opens an Ocean window: a field for the request, a microphone button, the answers, and tabs for the model, local model downloads, API keys and speech models, in Hebrew or English. It is a page served from this computer to this computer only, opened in Microsoft Edge's app mode; nothing in it is loaded from the internet. It runs dry-run and background tasks; Drive stays in the text screen (`OCEAN_TEXT=1`), which also opens if the window cannot. Checked in a browser in the cloud, not yet on a Windows PC.
- **Speak a request.** Type `speech` once to download a speech model that runs on this computer (for Hebrew, `whisper:ivrit-turbo`, ivrit.ai's Whisper trained for Hebrew), then `talk`: say what you want done and press Enter. The recording is transcribed on this computer and is not sent anywhere. Not yet run on a physical PC.
- **A model picker.** Type `model` in the Ocean window: it lists the hosted models whose key is set and the models pulled in Ollama on this computer (for example `gemma4:e4b`), and says who gets the screen for each. The next task uses the new model.
- **The conversation follows the model.** The brain keeps the last tasks of the window (request and result, in memory, 30 minutes) and gives them to whichever model plans the next task.
- **A setup .exe** around the MSI.

Status: a pre-release. Every build is installed, checked and removed on a GitHub Windows runner. Drive mode has not run on a physical PC, a scaled display or a second monitor yet, and no local model has been measured.
