# GREG Desktop Cockpit (`apps/greg-desktop`)

Lightweight Tauri v2 desktop wrapper scaffold for the turnkey `greg.app` local control plane (`LIVE=false`).

- Launches or attaches strictly to the loopback `http://127.0.0.1:8765` `python -m greg.app` server.
- Holds zero credentials, zero policy, and zero live-execution authority.
- All founder grading and graduation envelopes remain Ed25519-signed through the Body inbox.

## Local Development

```bash
# 1. Start the local dry-run control plane
python scripts/launch_greg_app.py

# 2. Check the Rust/Tauri wrapper scaffold
cargo check --manifest-path apps/greg-desktop/Cargo.toml
```

*(Note: full Tauri v2 bundling requires platform WebView libraries and the Tauri CLI; this scaffold ships zero external JS build steps and keeps `LIVE=false`.)*
