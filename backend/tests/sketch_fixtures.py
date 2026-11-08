"""Explicit authoring helpers for the current sketch contract."""
from app.arc_geometry import create_arc_support


def authored_arc(entity):
    return {**entity, "support_circle": create_arc_support(entity["start"], entity["through"], entity["end"])}
