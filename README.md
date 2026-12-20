# X COLLECTOR for Hermes

Find out how much SOL might be recoverable from empty token accounts and excess rent on Solana Mainnet. The local Hermes command shows the destination and full public address before it sends a single read-only request. No wallet connection, API key or signature is needed.

## Install

Use a personal [Hermes Agent](https://hermesagent.com/) CLI profile on macOS or Linux with Hermes 1.0.7 or later. Review the source before enabling the plugin. If you installed a pilot manually, use a fresh profile to avoid duplicate registrations.

```sh
hermes plugins install MDD-MSCH/xc-discovery --no-enable
hermes plugins enable xc-discovery --no-allow-tool-override
```

Restart Hermes. The plugin registers both `/xc-scan` and the `xc-discovery:solana-rent-recovery` skill. No separate skill install is needed. To disable it, run `hermes plugins disable xc-discovery` and restart Hermes.

## Try the offline demo

Type `/xc-scan demo` in the local Hermes CLI. The synthetic example shows one empty account worth **0.002039280 SOL** before fees. It makes no HTTP requests and consumes no scan allowance.

Ask Hermes “What is the difference between SAFE and ACTIVE?” for an explanation. The skill can check the format of one public address offline and explain the service policy. Live discovery is an operator action.

## Check a public address

1. Enter `/xc-scan <PUBLIC_ADDRESS>` yourself. Replace the placeholder with a single public Solana address. Never enter a seed phrase, private key or signing material.
2. Check the full address, destination and quota. **Cancel** is selected by default. Only **Scan once** submits a discovery. Missing or dismissed prompts stop the command.
3. Review the gross estimate before fees. **SAFE** counts eligible empty accounts that could be closed. **ACTIVE** counts accounts with excess rent. Excluded accounts contribute nothing to the estimate.

![Hermes confirmation panel with Cancel selected](docs/confirmation.png)

*Rendered from Hermes CLI output using a synthetic address and simulated input.*

The plugin cannot sign, create transactions or move funds. To review a recovery, open [X COLLECTOR](https://x-collector.goldenhourlabs.tech/) separately. No address or result is attached to the link. The site may require another scan. Review the current service and network fees there before making a decision.

## Privacy and limits

- Each confirmed discovery sends the public address, blockchain and network to `https://x-collector.goldenhourlabs.tech/api/v1/discoveries` via HTTPS. The service sees the source IP. The command and address may remain in local history or logs. The plugin reports aggregate counts and gross SOL.
- Anonymous scans use the outbound IP allowance, normally **2 per 24 hours** with a **60-second cooldown**. Hosts may share this limit. Wallet verification in the web app is separate. A timeout may still consume a scan. There are no automatic retries.
- The bundled skill may use the local Python client for an offline demo or address check, or fetch health, capabilities, public usage and pricing from the same API on request. It has no model-callable scan tool. The plugin adds no telemetry, credential storage, background polling or third-party Python dependencies.
- Use a trusted personal CLI with manual terminal approvals. Remote messaging and shared sessions cannot run the live command. A process with unrestricted shell or terminal control can impersonate the operator. Do not grant those privileges to an unattended agent.

## Standalone client and tests

From a reviewed checkout, Python 3.9+ can run the following offline.

```sh
python3 -I -B tests/test_xc.py
python3 -I skills/solana-rent-recovery/scripts/xc.py demo
```

Tests mock HTTPS and use minimal synthetic examples based on the [public API contract](https://x-collector.goldenhourlabs.tech/openapi.json). To check the plugin in Hermes, run `hermes plugins validate . --install-deps`. Hermes may download its own runtime.

For a manual alternative, run `python3 -I skills/solana-rent-recovery/scripts/xc.py owner-scan` yourself in an interactive terminal. Enter only a public address and review the confirmation challenge. This has the same network and quota effects as one approved CLI scan.

[Golden Hour Labs](https://goldenhourlabs.tech/) · [MIT license](LICENSE)
