"""Every way content enters GREG, and the plane it lands in (directive section 34, ask S34.A2).

GREG keeps four planes apart: data (what the world says), reasoning (what GREG concludes), authority (what the
founder signed) and execution (what the Gate lets run). Content from outside enters on exactly two kinds of
channel:

* a DATA channel retains it as untrusted evidence through ``greg.dataplane.ingest``. It is never a command and
  never grants scope, whatever it says: a validly signed founder envelope copied in as data stays data;
* an AUTHORITY channel puts a founder- or device-signed envelope in the body inbox, and only
  ``Body._ingest_one`` hands an inbox file to ``Body.apply``, which verifies the signature before anything
  happens and is the one place that records ``command.accepted``.

A third kind, a READ channel, takes the founder's words and keeps nothing: a question is answered from the ledger
opened read-only and is never retained, applied or recorded (greg/questions.py). It may not write anywhere.

Reasoning and execution have no ingress of their own: model output, capability results and organ answers reach
GREG only through one of these channels or as receipts of work GREG itself dispatched.

This module is the list. ``tests/unit/test_ingress_plane_conformance.py`` holds the code to it in both
directions: a ``dataplane.ingest`` call, inbox write, ``Body.apply`` call or ``command.accepted`` record
anywhere in ``greg/`` outside the function named here fails the test, as does a channel named here whose
function no longer does what it says. The test also drives every channel on a real body with hostile content.
The list grants nothing; it only says where to look.
"""
from __future__ import annotations

from dataclasses import dataclass

DATA = "data"
AUTHORITY = "authority"
READ = "read"


@dataclass(frozen=True)
class Channel:
    name: str
    plane: str           # DATA, AUTHORITY or READ
    path: str            # file under the repository root
    function: str        # qualified name inside that file
    guarantee: str


CHANNELS: tuple[Channel, ...] = (
    Channel("intake.live", DATA, "greg/body.py", "Body.ingest_intake",
            "files dropped in intake/ are read by a running body as untrusted evidence; never applied"),
    Channel("intake.stopped", DATA, "greg/body.py", "ingest_external",
            "local intake while the body is stopped; untrusted evidence only"),
    Channel("organ.bridge", DATA, "greg/organ_bridge.py", "record_exchange",
            "an organ's signed transport message is retained as untrusted content; transport authenticity "
            "is not authority"),
    Channel("inbox", AUTHORITY, "greg/body.py", "Body._ingest_one",
            "an inbox file reaches Body.apply, which verifies the founder or device signature first"),
    Channel("remote.command", AUTHORITY, "greg/remote.py", "handle",
            "POST /api/command pre-verifies the envelope, then writes it to the inbox, where it is verified again"),
    Channel("signed.local", AUTHORITY, "greg/body.py", "send_signed",
            "signs with a key the caller holds and writes the envelope to the inbox"),
    Channel("rehearsal.signed", AUTHORITY, "greg/rehearsal.py", "_post",
            "the credential-free rehearsal signs with its own test key and writes to the inbox"),
    Channel("question", READ, "greg/questions.py", "answer",
            "a question in plain words (CLI, console, signed phone read) is answered from the ledger opened "
            "read-only; its words choose records to read and are never retained, applied or recorded"),
)

# The one function that records an accepted command, and the layout definition that names the inbox folders.
COMMAND_WRITER = ("greg/body.py", "Body.apply")
INBOX_LAYOUT = ("greg/body.py", "Layout.__init__")


def channel(name: str) -> Channel:
    for c in CHANNELS:
        if c.name == name:
            return c
    raise KeyError(name)
