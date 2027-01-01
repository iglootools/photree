"""
Filesystem integration tests — full import/check/export workflow.

Face detection is an injected capability: the import/refresh library
functions skip it unless a caller passes ``analyzer_factory`` (see
``photree.album.derived.faces.detect.memoized_face_analyzer_factory``). These tests
drive those functions directly and inject nothing, so the ~288 MB InsightFace
model is never loaded.

CLI tests satisfy the system-dependency gate with a fake runtime
(``tests.fakes.ALL_DEPS_RUNTIME``), which has ``sips`` on every system. A command
that then reaches a conversion uses the image engine of the system, and fails on
the test's fake media either way, which neither can read.
"""
