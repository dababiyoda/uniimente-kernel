# Taking a credential away from a running GREG

Founder directive of 2026-12-23: withdrawing one credential must not require stopping the institution. GREG keeps
running; only what needed that credential stops.

## On the machine

`greg secret remove <name>`, or remove the item from the host's keyring (Linux:
`secret-tool clear service uniimente.greg account <name>`; macOS: Keychain Access). No restart.

| Where the credential was kept | When its use stops |
|---|---|
| GREG's file, used by a tool | the next use is refused |
| GREG's file, a model key | the next model call is not made, also in a build that is already running |
| the host's keyring, used by a tool | the next use is refused |
| the host's keyring, a model key | the next model call is not made, also in a build that is already running |

The same applies to a credential that is replaced or passes its expiry date. A keyring that is locked or does not
answer counts as withdrawn; the key is taken again within about a minute of the keyring answering.

A name kept in both places: `greg secret remove` keeps it removed. The keyring's copy is used again only after
`greg secret remove <name> --use-host-copy`.

**What stays possible**

- A call already sent to the vendor runs to its end or its timeout. GREG cannot take it back.
- The program's memory can hold the old value until Python frees it. Someone who can read the process's memory can
  read it.
- Work moves to another paid vendor only when you named that vendor in your model order. A stored key alone never
  makes a vendor a substitute.
- The `claude` command line keeps its own login. GREG does not hold it, so `greg secret remove` does not affect it: use
  `/logout` inside `claude`.

## At the vendor: only you can do this

Removing a key here does not cancel it. If it may have leaked, cancel it at the vendor **first**, since a copy
elsewhere keeps working until you do:

1. Sign in to the vendor's console, open its API keys page, and revoke or delete that key.
2. Look at that key's recent usage there for calls GREG did not make. `greg secret uses` lists each release by GREG.
3. Create a new key only if you still want the capability, and store it with `greg secret set <name>`.
4. GREG takes the new key on its next turn.

GREG does not revoke keys at a vendor: that is an external account change and no authority for it exists.

Tests: `tests/unit/test_greg_credential_use.py`, `tests/unit/test_greg_host_credential_store.py`.
