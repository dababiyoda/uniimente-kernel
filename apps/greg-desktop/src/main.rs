//! Minimal Tauri v2 desktop wrapper scaffold for UNIIMENTE / GREG (WO-0012).
//!
//! Strictly loopback-only (`127.0.0.1`) and `LIVE=false` by default.
//! Real runtime state, StopWatch enforcement, and signed grading live in
//! `python -m greg.app` fronting `~/.uniimente/greg`.

use std::env;

const DEFAULT_URL: &str = "http://127.0.0.1:8765/api/health";

fn is_loopback_url(url: &str) -> bool {
    url.starts_with("http://127.0.0.1:")
        || url.starts_with("http://localhost:")
        || url.starts_with("http://[::1]:")
}

fn main() {
    let target = env::var("GREG_APP_URL").unwrap_or_else(|_| DEFAULT_URL.to_string());
    if !is_loopback_url(&target) {
        eprintln!("greg-desktop refuses non-loopback target URL: {target}");
        std::process::exit(2);
    }
    let live = env::var("GREG_LIVE").unwrap_or_else(|_| "false".to_string());
    if matches!(live.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes" | "on") {
        eprintln!("greg-desktop refuses GREG_LIVE={live}; dry-run mode only");
        std::process::exit(2);
    }
    println!("UNIIMENTE / GREG Desktop Wrapper (scaffold, LIVE=false)");
    println!("Target health endpoint: {target}");
    println!("Start backend with: python scripts/launch_greg_app.py");
}
