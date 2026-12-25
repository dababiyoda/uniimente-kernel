"""Turnkey local "Press Turn On" GREG App (WO-0012).

Zero-build-step HTTP server and browser UI wired directly to the real GREG
Body, StopWatch, Metabolic Treasury, Tool Adapter Registry, Functional
Morphogenesis, Sleep-Time Compute, and Founder Grading Desk.

Strictly ``LIVE=false`` (dry-run) by default and binds to ``127.0.0.1``.
"""
from greg.app.server import GregAppState, create_app_server

__all__ = ["GregAppState", "create_app_server"]
