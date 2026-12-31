# GratefulNet

A self-hosted dashboard for your Tailscale home lab. It discovers the devices on your tailnet using the local Tailscale CLI and displays their connection status, traffic, and activity. It also shows local host metrics, local AI models, and health and Zero Data Retention (ZDR) checks for Gemma, Mistral, Qwen, Claude, OpenAI, and Grok, plus an OpenRouter credit indicator (green, amber, or red).

The application uses only the Python 3.9+ standard library and plain HTML, CSS, and JavaScript. No database, package installation, or build step is required. It is designed for macOS; preview mode and most live features also work on Linux, but detailed CPU, memory, and uptime metrics and the background service templates are macOS-specific.

## Try the demo

Open `preview.html` in a browser, or run:

```bash
cp config.example.json config.json
cp .env.example .env
python3 collector.py --preview
python3 server.py --preview
```

Visit http://127.0.0.1:8787. Preview mode uses the fictional devices in `samples/devices.json`, which uses reserved documentation addresses. The configuration and `.env` files are optional; the app also starts with the example configuration defaults.

## Connect your own tailnet

1. Install Tailscale on the computer that will run the dashboard and sign in to your tailnet.
2. Confirm that `tailscale status --json` works for your user. GratefulNet reads this local status and discovers all visible devices automatically. It does not need a Tailscale API key.
3. Copy `config.example.json` to `config.json` and edit it if you want custom device names or restrictions.
4. Start the dashboard:

```bash
python3 server.py --host tailscale --port 8787
```

5. Open `http://<your-host-MagicDNS-name>:8787` from a device on the same tailnet. Run `tailscale ip -4` on the dashboard host to find its Tailscale address.

The default bind address is the host's Tailscale IPv4 address. If Tailscale is unavailable, the server falls back to loopback. It refuses to bind to all interfaces. To run live mode only on the local computer, use:

```bash
python3 server.py --host 127.0.0.1 --port 8787
```

The dashboard has no login of its own and shows device names and addresses. Use Tailscale access controls to limit who can reach it, and do not expose it to the public internet. Triggering a cloud model test can incur API charges.

## Device configuration

Live devices are never limited to the sample file. `config.json` only customizes devices that exist on your tailnet. Keys under `devices` are the first label of a device's MagicDNS name, in lowercase.

```json
{
  "display_name": "GratefulNet",
  "host_name": "My Dashboard Host",
  "host_hardware": "",
  "external_volume": "/Volumes/ExampleDrive",
  "vm_process": "",
  "remote_ssh_target": "",
  "devices": {
    "my-laptop": {
      "display_name": "Work Laptop",
      "category": "computers",
      "category_label": "Computers",
      "illustration": "laptop",
      "passive_only": true,
      "featured": true
    }
  }
}
```

- `host_name` and `host_hardware`: optional labels for the computer running the dashboard. Leave blank for defaults.
- `external_volume`: optional additional disk to monitor.
- `vm_process`: optional local process name to watch; leave empty to disable.
- `devices.<name>.passive_only`: show the device only from local Tailscale status and block active commands and HTTP requests from the collector to that device.
- `devices.<name>.featured`: highlight the device in the dashboard.
- Categories: `computers`, `vms`, `mobile`, `infrastructure`.
- Illustrations: `mac-mini`, `macos-vm`, `mac-desktop`, `laptop`, `iphone`, `cloud-box`.
- `remote_ssh_target`: optional SSH target in `user@host` form for the standalone remote metrics helper. It is disabled by default, and normal dashboard collection does not call this helper.

Restart the server after changing configuration.

## API keys and AI monitoring

Put your own keys in `.env` or export them in your environment. Protect the file with `chmod 600 .env`.

```bash
# Replace the placeholders locally in .env; do not commit this file.
OPENROUTER_API_KEY=your-openrouter-key
ANTHROPIC_API_KEY=your-anthropic-key
OPENAI_API_KEY=your-openai-key
XAI_API_KEY=your-xai-key
```

All cloud keys are optional. Each cloud model uses its direct provider key first, then falls back to OpenRouter. If neither is set, it is marked as not configured. Local inference can use Magnitude and/or Ollama; both are optional.

Run a health check manually:

```bash
python3 llm_probe.py --no-cloud   # local models only, apart from the OpenRouter credit check if a key is set
python3 llm_probe.py              # local and configured cloud models
```

The macOS services below run this check every 12 hours. You can also use **Test Now** in the dashboard. On Linux, add a cron job such as:

```cron
0 */12 * * * cd /path/to/gratefulnet && /usr/bin/python3 llm_probe.py --quiet
```

### Zero Data Retention

Local models are marked ZDR verified only when their inference endpoint is loopback and they are not identified as cloud models. Copy `zdr_policy.example.json` to `zdr_policy.json` to record provider-confirmed account-level ZDR, or set the corresponding environment flags. Confirm this with your provider before enabling these flags. OpenRouter requests ask for ZDR routing; request-level settings alone are shown as partial. Direct xAI checks use the provider's ZDR response header.

### Environment variables

Process environment variables override `.env`, and `.env` overrides `config.json`. Use simple `KEY=value` lines in `.env`; the file is parsed as data and is not executed by a shell.

| Variable | Purpose |
| --- | --- |
| `OPENROUTER_API_KEY` | OpenRouter model checks and credit balance |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY` | Direct cloud provider checks |
| `MAGNITUDE_URL`, `OLLAMA_URL` | Local inference endpoints; defaults are loopback ports 10100 and 11434 |
| `XAI_API_BASE_URL` | Optional xAI-compatible API base URL |
| `LLM_PROBE_CLAUDE_MODEL`, `LLM_PROBE_OPENAI_MODEL`, `LLM_PROBE_GROK_MODEL` | Override the cloud model used for a provider |
| `OPENROUTER_ALIASES_FILE` | Optional JSON file mapping `claude`, `gpt`, and `grok` to OpenRouter model IDs |
| `CLAUDE_ZDR_CONFIRMED`, `OPENAI_ZDR_CONFIRMED`, `GROK_ZDR_CONFIRMED`, `OPENROUTER_ZDR_CONFIRMED` | Set to `true` only after confirming account-level ZDR |
| `OPENROUTER_GREEN_THRESHOLD`, `OPENROUTER_AMBER_THRESHOLD` | Remaining credit in USD; defaults 10 and 2 |
| `LLM_PROBE_LOCAL_TIMEOUT`, `LLM_PROBE_CLOUD_TIMEOUT`, `LLM_PROBE_SLOW_SECONDS` | Probe timeouts and slow-response threshold |
| `GRATEFULNET_CONFIG` | Use a different configuration JSON file |
| `GRATEFULNET_DISPLAY_NAME`, `GRATEFULNET_HOST_NAME`, `GRATEFULNET_HOST_HARDWARE` | Override dashboard and host labels |
| `GRATEFULNET_EXTERNAL_VOLUME`, `GRATEFULNET_VM_PROCESS` | Override optional disk and VM monitoring |
| `GRATEFULNET_PASSIVE_ONLY_HOSTS` | Additional comma-separated passive-only device names |
| `GRATEFULNET_REMOTE_SSH_TARGET` | Override the optional remote SSH helper target |
| `GRATEFULNET_HOST`, `GRATEFULNET_PORT`, `GRATEFULNET_REFRESH_SECONDS` | Server bind address, port, and refresh interval; command-line flags override these |

## Run automatically on macOS

### Start at login (no administrator access)

```bash
python3 render_launchd.py --mode agent
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.gratefulnet.dashboard.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.gratefulnet.llm-probe.plist
```

### Start at boot, before login

```bash
sudo bash install-daemon.sh "$(id -un)"
```

This installs both services as your regular user, removes existing GratefulNet user agents to avoid duplicates, and starts them. The dashboard reads `.env` itself, so no keys are written into the launchd files. Logs are stored in `~/Library/Logs/gratefulnet-*.log`. If you move the checkout, regenerate the launchd files.

To stop the login services:

```bash
launchctl bootout gui/$(id -u)/local.gratefulnet.dashboard
launchctl bootout gui/$(id -u)/local.gratefulnet.llm-probe
```

## Files and tests

- `collector.py`: collects Tailscale status and local metrics into `data/`.
- `server.py`: serves the dashboard and its JSON APIs.
- `llm_probe.py`: performs model health, ZDR, and credit checks.
- `settings.py`: loads local configuration.
- `static/`: web interface.
- `samples/devices.json`: fictional preview data.
- `launchd/`, `render_launchd.py`, `install-daemon.sh`: macOS service setup.

Run the tests, which use mocked model servers and do not make real cloud API calls:

```bash
python3 -m unittest discover -s tests -v
```

Rebuild the standalone demo after changing the interface or sample data:

```bash
python3 tools_build_preview.py
```

Snapshots, history, logs, and your local configuration stay on your machine and are excluded by `.gitignore`.

## License

No license has been added yet. Until the repository owner adds one, no permission to reuse, modify, or redistribute this code is granted beyond what GitHub's terms provide.
