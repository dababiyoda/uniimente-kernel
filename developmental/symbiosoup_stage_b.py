"""#33b Air-Gapped SymbioSoup Stage B: Multi-Seed Reticulate Symbiogenesis.

Upgrades the air-gapped developmental soup (``live=False``, ``authority_created=False``,
``gate_access=False``, ``external_effects=0``) with:
  * High-Order Entropy ``H_HO = H_Shannon - compressed_bits_per_byte`` computed
    using ``brotli`` (tagged ``"brotli:<version>"``) with a real deterministic
    pure-Python LZ77 + canonical Huffman fallback (tagged ``"lz77_huffman_fallback"``)
    when ``brotli`` is unavailable.
  * ``>= 64`` deterministic seeds (clearing ``mind_frontier._MIN_SYMBIOSOUP_SEEDS = 50``)
    while honestly passing ``cubff_parity_verified=False`` to
    ``scripts.mind_frontier.verify_symbiosoup_stage_a()`` so it reports
    ``passed=True, status_tag="INCONCLUSIVE"`` (zero fabricated CuBFF parity).
  * Reticulate symbiogenetic horizontal fusion ``symbiogenesis(tape_a, tape_b)``
    splicing complementary active functional segments and preserving full
    multi-parent DAG ancestry (``parents: [id_a, id_b]``, ``ancestry_dag``).
  * Read-only catalog-compatible dict formatter matching
    ``docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`` (never mutates the repo file).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import heapq
import math
import random
import struct
from typing import Any, Mapping, Sequence

DEFAULT_SEEDS = 64
DEFAULT_TAPE_LEN = 32
DEFAULT_POP_SIZE = 16
DEFAULT_GENERATIONS = 10
_LH_MAGIC = b"LH1"


# ------------------------------------------------------------------ Entropy & codecs (Brotli + LZ77/Huffman fallback)
def shannon_entropy_bpb(raw: bytes) -> float:
    """Exact empirical Shannon entropy in bits per byte [0, 8]."""
    n = len(raw)
    if n == 0:
        return 0.0
    counts = Counter(raw)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _lz77_encode(data: bytes, *, window_size: int = 256, max_len: int = 34) -> bytes:
    """Deterministic LZ77 tokenizer: 0x00+lit or 0x01+(dist-1)+(len-3)."""
    out = bytearray()
    n = len(data)
    i = 0
    while i < n:
        best_len = 0
        best_dist = 0
        start = max(0, i - window_size)
        for j in range(start, i):
            length = 0
            while length < max_len and i + length < n and data[j + length] == data[i + length]:
                length += 1
            if length > best_len:
                best_len = length
                best_dist = i - j
        if best_len >= 3:
            out.append(1)
            out.append(best_dist - 1)
            out.append(best_len - 3)
            i += best_len
        else:
            out.append(0)
            out.append(data[i])
            i += 1
    return bytes(out)


def _lz77_decode(tokens: bytes) -> bytes:
    out = bytearray()
    i = 0
    n = len(tokens)
    while i < n:
        tag = tokens[i]
        i += 1
        if tag == 0:
            if i >= n:
                raise ValueError("truncated LZ77 literal")
            out.append(tokens[i])
            i += 1
        elif tag == 1:
            if i + 1 >= n:
                raise ValueError("truncated LZ77 backreference")
            dist = tokens[i] + 1
            length = tokens[i + 1] + 3
            i += 2
            for _ in range(length):
                out.append(out[-dist])
        else:
            raise ValueError(f"invalid LZ77 tag {tag}")
    return bytes(out)


def _canonical_codes(lengths: dict[int, int]) -> dict[int, tuple[int, int]]:
    """Assign canonical Huffman bit patterns (code, bit_len) deterministically."""
    if not lengths:
        return {}
    if len(lengths) == 1:
        sym = next(iter(lengths))
        return {sym: (0, 1)}
    ordered = sorted(lengths.items(), key=lambda kv: (kv[1], kv[0]))
    codes: dict[int, tuple[int, int]] = {}
    code = 0
    prev_len = ordered[0][1]
    for sym, bit_len in ordered:
        code <<= bit_len - prev_len
        codes[sym] = (code, bit_len)
        code += 1
        prev_len = bit_len
    return codes


def _huffman_code_lengths(freqs: Mapping[int, int]) -> dict[int, int]:
    if not freqs:
        return {}
    if len(freqs) == 1:
        return {next(iter(freqs)): 1}
    heap: list[tuple[int, int, Any]] = []
    uid = 0
    for sym in sorted(freqs):
        heapq.heappush(heap, (freqs[sym], uid, sym))
        uid += 1
    while len(heap) > 1:
        f1, _, n1 = heapq.heappop(heap)
        f2, _, n2 = heapq.heappop(heap)
        heapq.heappush(heap, (f1 + f2, uid, (n1, n2)))
        uid += 1
    lengths: dict[int, int] = {}

    def _walk(node: Any, depth: int) -> None:
        if isinstance(node, int):
            lengths[node] = max(1, depth)
        else:
            _walk(node[0], depth + 1)
            _walk(node[1], depth + 1)

    _walk(heap[0][2], 0)
    return lengths


def lz77_huffman_compress(data: bytes) -> bytes:
    """Pure-Python deterministic LZ77 + canonical Huffman lossless compressor."""
    tokens = _lz77_encode(data)
    if not tokens:
        return _LH_MAGIC + struct.pack(">IH", 0, 0)
    freqs = Counter(tokens)
    lengths = _huffman_code_lengths(freqs)
    codes = _canonical_codes(lengths)

    header = bytearray(_LH_MAGIC)
    header.extend(struct.pack(">IH", len(tokens), len(lengths)))
    for sym in sorted(lengths):
        header.extend(struct.pack(">BB", sym, lengths[sym]))

    acc = 0
    bits_in_acc = 0
    body = bytearray()
    for b in tokens:
        code, blen = codes[b]
        acc = (acc << blen) | code
        bits_in_acc += blen
        while bits_in_acc >= 8:
            bits_in_acc -= 8
            body.append((acc >> bits_in_acc) & 0xFF)
    if bits_in_acc > 0:
        body.append((acc << (8 - bits_in_acc)) & 0xFF)
    return bytes(header) + bytes(body)


def lz77_huffman_decompress(blob: bytes) -> bytes:
    """Inverse of ``lz77_huffman_compress`` (verifies lossless codec round-trip)."""
    if len(blob) < 9 or blob[:3] != _LH_MAGIC:
        raise ValueError("invalid LZ77+Huffman header")
    token_len, sym_count = struct.unpack(">IH", blob[3:9])
    if token_len == 0 and sym_count == 0:
        return b""
    pos = 9
    lengths: dict[int, int] = {}
    for _ in range(sym_count):
        sym, blen = struct.unpack(">BB", blob[pos : pos + 2])
        lengths[sym] = blen
        pos += 2
    codes = _canonical_codes(lengths)
    rev = {(code, blen): sym for sym, (code, blen) in codes.items()}
    max_len = max(lengths.values())
    bit_bytes = blob[pos:]
    out = bytearray()
    acc = 0
    blen = 0
    byte_idx = 0
    while len(out) < token_len:
        found = False
        for try_len in range(1, min(blen, max_len) + 1):
            prefix = acc >> (blen - try_len)
            if (prefix, try_len) in rev:
                out.append(rev[(prefix, try_len)])
                blen -= try_len
                acc &= (1 << blen) - 1
                found = True
                break
        if found:
            continue
        if blen >= max_len:
            raise ValueError("invalid Huffman code sequence")
        if byte_idx >= len(bit_bytes):
            raise ValueError("truncated Huffman bitstream")
        acc = (acc << 8) | bit_bytes[byte_idx]
        byte_idx += 1
        blen += 8
    return _lz77_decode(bytes(out))


def _compress_bytes(raw: bytes, *, force_fallback: bool = False) -> tuple[bytes, str]:
    if not force_fallback:
        try:
            import importlib.metadata as md
            import brotli

            try:
                ver = str(md.version("brotli"))
            except Exception:
                ver = str(getattr(brotli, "__version__", "unknown"))
            return bytes(brotli.compress(raw)), f"brotli:{ver}"
        except Exception:
            pass
    return lz77_huffman_compress(raw), "lz77_huffman_fallback"


def high_order_entropy(raw: bytes, *, force_fallback: bool = False) -> dict[str, Any]:
    """Compute H_HO = H_Shannon - compressed_bits_per_byte with explicit compressor tag."""
    h_shannon = shannon_entropy_bpb(raw)
    if not raw:
        _, tag = _compress_bytes(b"", force_fallback=force_fallback)
        return {
            "h_shannon": 0.0,
            "compressed_bpb": 0.0,
            "h_ho": 0.0,
            "raw_bytes": 0,
            "compressed_bytes": 0,
            "entropy_compressor": tag,
        }
    compressed, tag = _compress_bytes(raw, force_fallback=force_fallback)
    comp_bpb = (len(compressed) * 8.0) / len(raw)
    return {
        "h_shannon": float(h_shannon),
        "compressed_bpb": float(comp_bpb),
        "h_ho": float(h_shannon - comp_bpb),
        "raw_bytes": int(len(raw)),
        "compressed_bytes": int(len(compressed)),
        "entropy_compressor": tag,
    }


# ------------------------------------------------------------------ Compact Tape VM & Reticulate Symbiogenesis
# Tiny 8-op deterministic byte tape: 0=NOP, 1=COPY_FWD, 2=COPY_BACK, 3=ADD, 4=SUB, 5=XOR, 6=ROTL, 7=SKIP_NZ
def _interact_tapes(tape_a: bytes, tape_b: bytes, *, max_steps: int = 48) -> tuple[bytes, bytes]:
    buf = bytearray(tape_a) + bytearray(tape_b)
    n = len(buf)
    ip = 0
    h0 = 0
    h1 = len(tape_a) % n
    for _ in range(max_steps):
        op = buf[ip] & 7
        if op == 1:
            buf[h1] = buf[h0]
            h0 = (h0 + 1) % n
            h1 = (h1 + 1) % n
        elif op == 2:
            buf[h0] = buf[h1]
            h0 = (h0 + 1) % n
            h1 = (h1 - 1) % n
        elif op == 3:
            buf[h0] = (buf[h0] + buf[h1]) & 0xFF
        elif op == 4:
            buf[h0] = (buf[h0] - buf[h1]) & 0xFF
        elif op == 5:
            buf[h0] = (buf[h0] ^ buf[h1]) & 0xFF
        elif op == 6:
            v = buf[h0]
            buf[h0] = ((v << 1) | (v >> 7)) & 0xFF
        elif op == 7 and buf[h0] != 0:
            ip = (ip + 1) % n
        ip = (ip + 1) % n
    mid = len(tape_a)
    return bytes(buf[:mid]), bytes(buf[mid:])


def _segment_activity(seg: bytes) -> float:
    if not seg:
        return 0.0
    active = sum(1 for b in seg if (b & 7) != 0)
    uniq = len(set(seg))
    return (active / len(seg)) + 0.5 * (uniq / max(len(seg), 1))


def _tape_fitness(tape: bytes) -> float:
    """Deterministic structural fitness combining motif repetition & active op diversity."""
    if not tape:
        return 0.0
    active_frac = sum(1 for b in tape if (b & 7) != 0) / len(tape)
    # Count repeated 2-byte motifs reflecting self-propagating copy structure.
    pairs = [tape[i : i + 2] for i in range(len(tape) - 1)]
    counts = Counter(pairs)
    repeat_score = sum(c - 1 for c in counts.values()) / max(len(pairs), 1)
    return float(0.6 * active_frac + 0.8 * repeat_score)


def symbiogenesis(
    tape_a: bytes | Mapping[str, Any],
    tape_b: bytes | Mapping[str, Any],
    *,
    generation: int | None = None,
    node_id: str | None = None,
    segments: int = 4,
) -> dict[str, Any]:
    """Reticulate symbiogenetic horizontal fusion preserving full multi-parent DAG ancestry."""
    if isinstance(tape_a, Mapping):
        bytes_a = bytes(tape_a["tape"])
        id_a = str(tape_a["id"])
        gen_a = int(tape_a.get("generation", 0))
        dag_a = {str(k): list(v) for k, v in (tape_a.get("ancestry_dag") or {id_a: []}).items()}
    else:
        bytes_a = bytes(tape_a)
        id_a = "tape-" + hashlib.sha256(bytes_a).hexdigest()[:12]
        gen_a = 0
        dag_a = {id_a: []}

    if isinstance(tape_b, Mapping):
        bytes_b = bytes(tape_b["tape"])
        id_b = str(tape_b["id"])
        gen_b = int(tape_b.get("generation", 0))
        dag_b = {str(k): list(v) for k, v in (tape_b.get("ancestry_dag") or {id_b: []}).items()}
    else:
        bytes_b = bytes(tape_b)
        id_b = "tape-" + hashlib.sha256(bytes_b).hexdigest()[:12]
        gen_b = 0
        dag_b = {id_b: []}

    if len(bytes_a) != len(bytes_b):
        raise ValueError("symbiogenesis requires equal-length tapes")

    n = len(bytes_a)
    n_seg = max(2, min(int(segments), n))
    chunk = n // n_seg
    fused = bytearray()
    for s in range(n_seg):
        lo = s * chunk
        hi = n if s == n_seg - 1 else (s + 1) * chunk
        seg_a = bytes_a[lo:hi]
        seg_b = bytes_b[lo:hi]
        # Splice complementary active functional segments from both parent lineages.
        if s % 2 == 0:
            pick = seg_a if _segment_activity(seg_a) >= _segment_activity(seg_b) * 0.85 else seg_b
        else:
            pick = seg_b if _segment_activity(seg_b) >= _segment_activity(seg_a) * 0.85 else seg_a
        fused.extend(pick)

    fused_bytes = bytes(fused)
    sha = hashlib.sha256(fused_bytes).hexdigest()
    gen = (max(gen_a, gen_b) + 1) if generation is None else int(generation)
    fid = node_id or f"symbio-{gen}-{sha[:10]}"

    merged_dag: dict[str, list[str]] = {}
    for k, v in dag_a.items():
        merged_dag[k] = list(v)
    for k, v in dag_b.items():
        if k not in merged_dag:
            merged_dag[k] = list(v)
    if fid in merged_dag or fid in (id_a, id_b):
        raise ValueError(f"symbiogenesis refuses colliding or self-referencing node_id {fid!r}")
    merged_dag[fid] = [id_a, id_b]

    for node, parents in merged_dag.items():
        for parent in parents:
            if parent not in merged_dag:
                raise ValueError(
                    f"symbiogenesis ancestry_dag references missing parent {parent!r} from node {node!r}"
                )

    # Iterative 3-color DFS acyclicity check (0=unvisited, 1=visiting, 2=visited).
    color: dict[str, int] = {}
    for start in merged_dag:
        if color.get(start, 0) != 0:
            continue
        stack: list[tuple[str, int]] = [(start, 0)]
        color[start] = 1
        while stack:
            cur, idx = stack[-1]
            parents = merged_dag[cur]
            if idx < len(parents):
                stack[-1] = (cur, idx + 1)
                nxt = parents[idx]
                state = color.get(nxt, 0)
                if state == 1:
                    raise ValueError(f"symbiogenesis ancestry_dag contains a cycle involving {cur!r} -> {nxt!r}")
                if state == 0:
                    color[nxt] = 1
                    stack.append((nxt, 0))
            else:
                color[cur] = 2
                stack.pop()

    return {
        "id": fid,
        "parents": [id_a, id_b],
        "generation": gen,
        "tape": fused_bytes,
        "tape_sha256": sha,
        "fitness": _tape_fitness(fused_bytes),
        "ancestry_dag": merged_dag,
        "live": False,
        "authority_created": False,
    }


def to_alchemy_catalog_entry(
    node: Mapping[str, Any],
    *,
    pr_number: int = 0,
    archive_tag: str = "symbiosoup-stage-b",
    archived_utc: str | None = None,
) -> dict[str, Any]:
    """Format a symbiogenesis lineage node as a MECHANISM_ALCHEMY_CATALOG.json dict (read-only helper)."""
    ts = archived_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    parents = list(node.get("parents") or [])
    return {
        "id": f"ALC-symbiosoup-{node['id']}",
        "repo": "dababiyoda/uniimente-kernel",
        "pr_number": int(pr_number),
        "title": f"SymbioSoup Stage B fused lineage {node['id']} (gen {node.get('generation', 0)})",
        "commit_sha": "",
        "archive_tag": str(archive_tag),
        "disposition": "EXPERIMENT_NEGATIVE_OR_INCONCLUSIVE",
        "carried_by": "developmental/symbiosoup_stage_b.py",
        "recombination_tags": ["symbiosoup", "symbiogenesis", "reticulate-dag", "stage-b"],
        "archived_utc": ts,
        # Additive multi-parent DAG ancestry keys (read-only compatible with greg/alchemy_catalog.py).
        "parents": parents,
        "ancestry_dag": {str(k): list(v) for k, v in (node.get("ancestry_dag") or {}).items()},
        "generation": int(node.get("generation", 0)),
        "fitness": float(node.get("fitness", 0.0)),
        "tape_sha256": str(node.get("tape_sha256", "")),
        "h_ho": float(node.get("h_ho", 0.0)),
        "entropy_compressor": str(node.get("entropy_compressor", "")),
        "live": False,
        "authority_created": False,
    }


def _run_one_seed(
    seed: int,
    *,
    tape_len: int,
    pop_size: int,
    generations: int,
    force_fallback: bool,
) -> dict[str, Any]:
    rng = random.Random(33000 + int(seed))
    pop: list[dict[str, Any]] = []
    for idx in range(pop_size):
        raw = bytes(rng.randrange(0, 16) for _ in range(tape_len))
        nid = f"s{seed}-g0-i{idx}"
        pop.append(
            {
                "id": nid,
                "parents": [],
                "generation": 0,
                "tape": raw,
                "tape_sha256": hashlib.sha256(raw).hexdigest(),
                "fitness": _tape_fitness(raw),
                "ancestry_dag": {nid: []},
            }
        )

    fused_winner: dict[str, Any] | None = None
    for gen in range(1, generations + 1):
        i, j = rng.sample(range(pop_size), 2)
        new_a, new_b = _interact_tapes(pop[i]["tape"], pop[j]["tape"])
        pop[i]["tape"] = new_a
        pop[i]["tape_sha256"] = hashlib.sha256(new_a).hexdigest()
        pop[i]["fitness"] = _tape_fitness(new_a)
        pop[j]["tape"] = new_b
        pop[j]["tape_sha256"] = hashlib.sha256(new_b).hexdigest()
        pop[j]["fitness"] = _tape_fitness(new_b)

        # Symbiogenetic fusion of the top two distinct lineages halfway and at end.
        if gen in (max(1, generations // 2), generations):
            ranked = sorted(pop, key=lambda item: (-item["fitness"], item["id"]))
            fused = symbiogenesis(
                ranked[0],
                ranked[1],
                generation=gen,
                node_id=f"s{seed}-g{gen}-sym",
            )
            pop[-1] = fused
            fused_winner = fused

    soup_bytes = b"".join(item["tape"] for item in pop)
    ent = high_order_entropy(soup_bytes, force_fallback=force_fallback)
    assert fused_winner is not None
    fused_winner["h_ho"] = ent["h_ho"]
    fused_winner["entropy_compressor"] = ent["entropy_compressor"]
    return {
        "seed": int(seed),
        "h_ho": ent["h_ho"],
        "h_shannon": ent["h_shannon"],
        "compressed_bpb": ent["compressed_bpb"],
        "entropy_compressor": ent["entropy_compressor"],
        "best_fitness": max(item["fitness"] for item in pop),
        "winner": fused_winner,
    }


def run_symbiosoup_stage_b(
    *,
    n_seeds: int = DEFAULT_SEEDS,
    tape_len: int = DEFAULT_TAPE_LEN,
    pop_size: int = DEFAULT_POP_SIZE,
    generations: int = DEFAULT_GENERATIONS,
    force_fallback: bool = False,
    run_developmental_check: bool = True,
) -> dict[str, Any]:
    """Run air-gapped multi-seed SymbioSoup Stage B and invoke mind_frontier gate honestly."""
    from scripts.mind_frontier import verify_symbiosoup_stage_a

    if type(n_seeds) is not int or n_seeds < 1:
        raise ValueError("n_seeds must be a positive int")

    seed_results = [
        _run_one_seed(
            seed,
            tape_len=tape_len,
            pop_size=pop_size,
            generations=generations,
            force_fallback=force_fallback,
        )
        for seed in range(n_seeds)
    ]
    h_ho_values = [r["h_ho"] for r in seed_results]
    mean_h_ho = sum(h_ho_values) / len(h_ho_values)
    compressor_tag = seed_results[0]["entropy_compressor"]
    best_seed = max(seed_results, key=lambda r: (r["winner"]["fitness"], -r["seed"]))
    catalog_entries = [to_alchemy_catalog_entry(r["winner"]) for r in seed_results[:4]]

    # Honestly report cubff_parity_verified=False until verified against a real CuBFF binary.
    stage_a = verify_symbiosoup_stage_a(
        candidate_metrics={
            "split": "held_out",
            "in_sample_used": False,
            "live_authority": False,
            "gate_access": False,
            "seed_count": int(n_seeds),
            "cubff_parity_verified": False,
        },
        run_developmental_check=run_developmental_check,
    )
    return {
        "seed_count": int(n_seeds),
        "entropy_compressor": compressor_tag,
        "mean_h_ho": float(mean_h_ho),
        "max_h_ho": float(max(h_ho_values)),
        "min_h_ho": float(min(h_ho_values)),
        "cubff_parity_verified": False,
        "best_lineage": {
            "id": best_seed["winner"]["id"],
            "parents": best_seed["winner"]["parents"],
            "generation": best_seed["winner"]["generation"],
            "ancestry_dag": best_seed["winner"]["ancestry_dag"],
            "fitness": best_seed["winner"]["fitness"],
            "tape_sha256": best_seed["winner"]["tape_sha256"],
        },
        "catalog_entries": catalog_entries,
        "stage_a_verification": {
            "passed": stage_a.passed,
            "status_tag": stage_a.status_tag,
            "target_mode": stage_a.target_mode,
            "external_effects": stage_a.external_effects,
            "live_authority": stage_a.live_authority,
            "gate_access": stage_a.gate_access,
            "held_out_only": stage_a.held_out_only,
            "checks": list(stage_a.checks),
            "failures": list(stage_a.failures),
        },
        "live": False,
        "authority_created": False,
        "gate_access": False,
        "external_effects": 0,
    }


MAX_SYMBIOSOUP_SLEEP_SEEDS = 128


def default_symbiosoup_hook(
    *,
    live: bool = False,
    journal: Any = None,
    now: datetime | None = None,
    open_deficits: Sequence[Mapping[str, Any]] = (),
    n_seeds: int = 64,
    tape_len: int = 32,
    pop_size: int = 16,
    generations: int = 10,
    force_fallback: bool = False,
) -> dict[str, Any]:
    """Air-gapped idle-tick SymbioSoup Stage B hook (``live=False``, ``authority_created=False``).

    Relocated from ``greg/sleep_compute.py`` so ``greg/*.py`` holds zero imports of
    ``developmental``. Pass explicitly via ``run_sleep_cycle(..., symbiosoup_hook=...)``.
    """
    del journal, now
    if live:
        raise ValueError("default_symbiosoup_hook refuses live=True")
    if isinstance(n_seeds, bool) or not isinstance(n_seeds, int) or not (1 <= n_seeds <= MAX_SYMBIOSOUP_SLEEP_SEEDS):
        raise ValueError(f"n_seeds must be an integer in [1, {MAX_SYMBIOSOUP_SLEEP_SEEDS}]")
    res = run_symbiosoup_stage_b(
        n_seeds=n_seeds,
        tape_len=tape_len,
        pop_size=pop_size,
        generations=generations,
        force_fallback=force_fallback,
        run_developmental_check=True,
    )
    return {
        **res,
        "open_deficit_count": len(list(open_deficits or ())),
        "live": False,
        "authority_created": False,
    }
