"""Directive ask S33.A2 (unit MU-C): each rule that bounds or records a credential's use must fail a behavioural test
when removed.

    python scripts/ci/check_credential_use_mutants.py

Mutants are applied to greg/capabilities.py, greg/mcp_tools.py, greg/models.py and greg/body.py in a scratch copy of the repository,
never to the working tree. The Body half (tests/integration/test_greg_credential_use_mission.py) sends a real token to
a loopback service, and skips on a host without bubblewrap; there its mutants survive and the gate fails rather than
pass. Exit status 1 if any mutant survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

BROKER, TOOLS, BODY = "greg/capabilities.py", "greg/mcp_tools.py", "greg/body.py"
UNIT = "tests/unit/test_greg_credential_use.py"
MISSION = "tests/integration/test_greg_credential_use_mission.py"
MUTANTS = [      # judged by the Body half: a real mission, a real confined client, a service that records its headers
    (TOOLS, "a login is sent to whatever host the approved call names",
     '    if login and _endpoint(login["server"]) != _endpoint(params["url"]):', "    if False:"),
    (TOOLS, "a login goes to any server on its host",
     '_endpoint(login["server"]) != _endpoint(params["url"])', 'remote_url(login["server"]) != host'),
    (TOOLS, "a login's release is not recorded",
     "    if bearer:        # the release", "    if bearer and not login:        # the release"),
    (BODY, "the running body does not record uses", ", audit=self._credential_used)", ")"),
]
BROKER_MUTANTS = [
    (TOOLS, "a local server is given a login record, refresh token included",
     "    if login:\n        ctx.secrets.refuse(handle,", "    if False:\n        ctx.secrets.refuse(handle,"),
    (BROKER, "a host-bound handle is released to any host", '        if bound.get("hosts"):', "        if False:"),
    (BROKER, "a caller that cannot say where a bound handle goes is given it",
     "            if outside is None or outside:", "            if outside:"),
    (BROKER, "an expired handle is still released",
     '        if bound.get("expires_at") and _expiry(', '        if False and _expiry('),
    (BROKER, "a release leaves no record", '        self._record("released", name, hosts, use)\n', ""),
    (BROKER, "a refusal leaves no record", '        self._record("refused", name, hosts, use, why)\n', ""),
    (BROKER, "storing a new key silently unbinds the handle",
     'kept = prior.get("hosts") if hosts is None', "kept = [] if hosts is None"),
    (BROKER, "the bounds are listed as a handle", "        return sorted(set(self._file()) - {self.BOUNDS})",
     "        return sorted(self._file())"),
    (BODY, "a running body keeps a model key that was removed, replaced or expired",
     "        self._drop_withdrawn_model_keys()\n", ""),
]

MODELS, CHILD = "greg/models.py", "greg/model_child.py"
WITHDRAWAL = "tests/unit/test_greg_model_key_withdrawal.py"
WITHDRAWAL_MUTANTS = [
    (MODELS, "a route keeps sending a key the founder withdrew", "if self.still_held is not None and not self.still_held():",
     "if False:"),
    (MODELS, "a withdrawal is counted as the provider failing", ' or event.get("class") == WITHDRAWN:', ":"),
    (BROKER, "a key kept in the host's own store is never asked for again",
     "return self.usable(name, host_store=True) ==", "return self._file().get(name) is None or self.usable(name) =="),
    (BODY, "a running body never notices a host-stored key change", "if self.monotonic() >= self._host_keys_due:", "if False:"),
    (BODY, "the host's store is asked on every turn", "self._host_keys_due = now + max(HOST_KEYS_SECONDS, 60 * (now - began))",
     "self._host_keys_due = 0.0"),
    (BROKER, "a removed handle falls through to the copy in the host's store",
     '                    bounds[name] = {"withdrawn":', '                    _ = {"withdrawn":'),
    (BROKER, "limits that cannot be read release the credential anywhere",
     '            raise CapabilityError(f"the limits stored for', '            return {}\n            raise CapabilityError(f"the limits stored for'),
    (BODY, "a credential file that cannot be read ends the body",
     "                return self.secrets.usable(handle, **where)\n            except Exception:",
     "                return self.secrets.usable(handle, **where)\n            except KeyError:"),
    (BROKER, "a renewal brings back a login the founder removed",
     "if expected is not None and data.get(name) != expected:", "if False:"),
    (CHILD, "the Anthropic key follows a redirect to another host",
     "http_client=anthropic.DefaultHttpxClient(follow_redirects=False)", "http_client=anthropic.DefaultHttpxClient()"),
    (TOOLS, "an answer that repeats a credential reaches the ledger with it",
     'item = item.replace(piece, "[credential]")\n            return', "pass\n            return"),
    (BROKER, "two writers undo each other", "            fcntl.flock(fd, fcntl.LOCK_EX)\n", ""),
    (BROKER, "a reader sees a half-written store", "            os.replace(staged, self.path)\n",
     "            open(self.path, 'w').write(open(staged).read()); os.chmod(self.path, 0o600); os.unlink(staged)\n"),
]

if __name__ == "__main__":
    failed = [run(MUTANTS, MISSION, prefix="credential-use-mission-mutants-"),
              run(BROKER_MUTANTS, UNIT, prefix="credential-use-mutants-"),
              run(WITHDRAWAL_MUTANTS, WITHDRAWAL, prefix="credential-withdrawal-mutants-")]
    raise SystemExit(int(any(failed)))
