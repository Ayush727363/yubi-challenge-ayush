"""Labelled synthetic call generator.

Must never depend on the engine, detectors or semantic packages, directly or transitively: labels
have to be independent of what is being evaluated. Enforced by tests/arch/test_imports.py.
"""
