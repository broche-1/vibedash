"""Vercel entry point for the dedicated Wonderframed app-host project."""
from control_plane.hosted import Gateway


class handler(Gateway):
    """Explicit entry class for Vercel Python handler discovery."""
