"""Scientific Organ #24: Spectral Coherence, Haar Wavelets, N-D Kalman & SIR Particle Filter.

All heavy numerical packages (``numpy``, ``scipy``) are imported lazily inside functions
so missing optional wheels abstain cleanly with ``DEPENDENCY_UNAVAILABLE``.
No files, network, subprocesses, or external authority are touched.
"""
from __future__ import annotations

import math
from typing import Any

_MAX_LEN = 4096
_MAX_KALMAN_DIM = 8
_MAX_KALMAN_STEPS = 500
_MAX_PARTICLES = 1024
_MAX_PF_STEPS = 200


def _dep_abstain(pkg: str, *, reason: str | None = None) -> dict[str, Any]:
    msg = reason or f"DEPENDENCY_UNAVAILABLE: {pkg}"
    return {
        "output": None,
        "certificate": {
            "reason": "DEPENDENCY_UNAVAILABLE",
            "missing_dependency": pkg,
            "authority_created": False,
        },
        "status": "ABSTAIN",
        "abstention_state": "DEPENDENCY_UNAVAILABLE",
        "missing": [msg],
        "authority_created": False,
    }


def _abstain(reason: str, *, state: str = "UNRESOLVED_ABSTAIN") -> dict[str, Any]:
    return {
        "output": None,
        "certificate": {"reason": reason, "authority_created": False},
        "status": "ABSTAIN",
        "abstention_state": state,
        "missing": [reason],
        "authority_created": False,
    }


def _is_finite_num(v: Any) -> bool:
    return type(v) in (int, float) and math.isfinite(v) and -1e12 <= float(v) <= 1e12


def _check_seq(vals: Any, *, min_len: int, max_len: int, name: str) -> list[float] | None:
    if not isinstance(vals, (list, tuple)) or not (min_len <= len(vals) <= max_len):
        return None
    out: list[float] = []
    for v in vals:
        if not _is_finite_num(v):
            return None
        out.append(float(v))
    return out


def _check_matrix(mat: Any, *, max_dim: int) -> list[list[float]] | None:
    if not isinstance(mat, (list, tuple)) or not (1 <= len(mat) <= max_dim):
        return None
    rows: list[list[float]] = []
    ncols: int | None = None
    for row in mat:
        if not isinstance(row, (list, tuple)) or not (1 <= len(row) <= max_dim):
            return None
        if ncols is None:
            ncols = len(row)
        elif len(row) != ncols:
            return None
        parsed: list[float] = []
        for v in row:
            if not _is_finite_num(v):
                return None
            parsed.append(float(v))
        rows.append(parsed)
    return rows


# ------------------------------------------------------------------ 1. FFT coherence & phase-lag
def spectral_coherence(
    x: list[float],
    y: list[float],
    *,
    fs: float = 1.0,
    nperseg: int | None = None,
) -> dict[str, Any]:
    """Compute Welch cross-spectral coherence, phase lag, and dominant FFT frequency."""
    try:
        import numpy as np
        from scipy import fft as sp_fft
        from scipy import signal as sp_signal
    except ImportError as exc:
        pkg = exc.name or "scipy"
        return _dep_abstain(pkg)

    xv = _check_seq(x, min_len=16, max_len=_MAX_LEN, name="x")
    yv = _check_seq(y, min_len=16, max_len=_MAX_LEN, name="y")
    if xv is None or yv is None or len(xv) != len(yv):
        return _abstain("x and y must be equal-length finite sequences in [16, 4096]")
    if not _is_finite_num(fs) or float(fs) <= 0.0:
        return _abstain("fs must be positive and finite")
    fs_f = float(fs)
    n = len(xv)
    seg = max(8, n // 2) if nperseg is None else nperseg
    if type(seg) is not int or not (4 <= seg <= n):
        return _abstain("nperseg must be an integer in [4, len(x)]")
    noverlap = seg // 2

    xa = np.asarray(xv, dtype=np.float64)
    ya = np.asarray(yv, dtype=np.float64)
    if float(np.std(xa)) == 0.0 or float(np.std(ya)) == 0.0:
        return _abstain("constant signal has undefined spectral coherence")

    freqs, coh = sp_signal.coherence(
        xa, ya, fs=fs_f, window="hann", nperseg=seg, noverlap=noverlap, detrend="constant"
    )
    _, pxy = sp_signal.csd(
        xa, ya, fs=fs_f, window="hann", nperseg=seg, noverlap=noverlap, detrend="constant"
    )
    if len(freqs) < 2:
        return _abstain("insufficient frequency bins")

    # Skip DC bin (index 0) and require non-trivial cross-power so zero-power Nyquist noise cannot hijack peak.
    coh_ac = np.clip(np.asarray(coh[1:], dtype=np.float64), 0.0, 1.0)
    pxy_mag = np.abs(np.asarray(pxy[1:], dtype=np.complex128))
    if not np.all(np.isfinite(coh_ac)) or not np.all(np.isfinite(pxy_mag)):
        return _abstain("non-finite coherence values")
    max_mag = float(np.max(pxy_mag))
    if max_mag <= 0.0:
        return _abstain("zero cross-spectral power")
    active = pxy_mag >= (0.05 * max_mag)
    score = np.where(active, coh_ac, -1.0)
    peak_offset = int(np.argmax(score))
    peak_idx = peak_offset + 1
    peak_freq = float(freqs[peak_idx])
    peak_coh = float(coh_ac[peak_offset])
    cross_val = complex(pxy[peak_idx])
    # scipy.signal.csd(x, y) uses conj(X) * Y, so y(t)=x(t-tau) yields negative angle.
    phase_lag_rad = float(-math.atan2(cross_val.imag, cross_val.real))
    phase_lag_samples = float(
        phase_lag_rad * fs_f / (2.0 * math.pi * peak_freq) if peak_freq > 0.0 else 0.0
    )

    x_centered = xa - float(np.mean(xa))
    spec = np.abs(sp_fft.rfft(x_centered))
    fft_freqs = sp_fft.rfftfreq(n, d=1.0 / fs_f)
    fft_peak_idx = int(np.argmax(spec[1:])) + 1 if len(spec) > 1 else 0
    fft_dom_freq = float(fft_freqs[fft_peak_idx])

    output = {
        "mode": "spectral_coherence",
        "peak_freq_hz": peak_freq,
        "peak_coherence": peak_coh,
        "fft_dominant_freq_hz": fft_dom_freq,
        "phase_lag_rad": phase_lag_rad,
        "phase_lag_samples": phase_lag_samples,
    }
    certificate = {
        "mode": "spectral_coherence",
        "fs": fs_f,
        "n_samples": n,
        "nperseg": seg,
        "noverlap": noverlap,
        "peak_bin": peak_idx,
        "fft_peak_bin": fft_peak_idx,
        "window": "hann",
        "detrend": "constant",
        "cross_power_real": float(cross_val.real),
        "cross_power_imag": float(cross_val.imag),
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


def _pure_dft_bin(vals: list[float], k: int) -> complex:
    n = len(vals)
    two_pi_k_n = -2.0 * math.pi * k / n
    re = 0.0
    im = 0.0
    for t, v in enumerate(vals):
        ang = two_pi_k_n * t
        re += v * math.cos(ang)
        im += v * math.sin(ang)
    return complex(re, im)


def _pure_hann(m: int) -> list[float]:
    # Matches scipy.signal.get_window("hann", m, fftbins=True) (periodic Hann).
    return [0.5 - 0.5 * math.cos(2.0 * math.pi * i / m) for i in range(m)]


def verify_spectral_coherence(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "peak_freq_hz", "peak_coherence", "fft_dominant_freq_hz", "phase_lag_rad", "phase_lag_samples"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "spectral_coherence":
        return {"shape": False}
    if any(not _is_finite_num(output[k]) for k in req - {"mode"}):
        return {"finite": False}
    xv = _check_seq(spec.get("x"), min_len=16, max_len=_MAX_LEN, name="x")
    yv = _check_seq(spec.get("y"), min_len=16, max_len=_MAX_LEN, name="y")
    fs = spec.get("fs", 1.0)
    if xv is None or yv is None or len(xv) != len(yv) or not _is_finite_num(fs) or float(fs) <= 0.0:
        return {"inputs": False}
    fs_f = float(fs)
    n = len(xv)
    seg = cert.get("nperseg")
    noverlap = cert.get("noverlap")
    peak_bin = cert.get("peak_bin")
    fft_bin = cert.get("fft_peak_bin")
    if (
        type(seg) is not int
        or not (4 <= seg <= n)
        or type(noverlap) is not int
        or noverlap != seg // 2
        or type(peak_bin) is not int
        or not (1 <= peak_bin <= seg // 2)
        or type(fft_bin) is not int
        or not (1 <= fft_bin <= n // 2)
    ):
        return {"cert_shape": False}
    expected_seg = max(8, n // 2) if spec.get("nperseg") is None else spec["nperseg"]
    if seg != expected_seg:
        return {"cert_shape": False}

    step = seg - noverlap
    win = _pure_hann(seg)
    pxx = 0.0
    pyy = 0.0
    pxy = 0j
    count = 0
    for start in range(0, n - seg + 1, step):
        sx = xv[start : start + seg]
        sy = yv[start : start + seg]
        mx = sum(sx) / seg
        my = sum(sy) / seg
        wx = [(v - mx) * w for v, w in zip(sx, win)]
        wy = [(v - my) * w for v, w in zip(sy, win)]
        fx = _pure_dft_bin(wx, peak_bin)
        fy = _pure_dft_bin(wy, peak_bin)
        pxx += (fx.conjugate() * fx).real
        pyy += (fy.conjugate() * fy).real
        pxy += fx.conjugate() * fy
        count += 1
    if count == 0 or pxx <= 0.0 or pyy <= 0.0:
        return {"nonzero_power": False}

    coh_re = (abs(pxy) ** 2) / (pxx * pyy)
    coh_re = max(0.0, min(1.0, coh_re))
    freq_re = peak_bin * fs_f / seg
    phase_re = -math.atan2(pxy.imag, pxy.real)
    lag_samp_re = phase_re * fs_f / (2.0 * math.pi * freq_re)

    # Verify FFT dominant frequency bin independently for all allowed n <= _MAX_LEN.
    mx_all = sum(xv) / n
    xc = [v - mx_all for v in xv]
    fft_freq_re = fft_bin * fs_f / n
    fft_bin_mag = abs(_pure_dft_bin(xc, fft_bin))
    fft_is_peak = True
    try:
        import numpy as np
        mags = np.abs(np.fft.rfft(np.asarray(xc, dtype=np.float64)))
        if len(mags) <= 1 or fft_bin >= len(mags):
            fft_is_peak = False
        else:
            ref_mag = float(mags[fft_bin])
            if not math.isfinite(ref_mag) or float(np.max(mags[1:])) > ref_mag * (1.0 + 1e-6) + 1e-9:
                fft_is_peak = False
    except ImportError:
        for k in range(1, n // 2 + 1):
            if abs(_pure_dft_bin(xc, k)) > fft_bin_mag * (1.0 + 1e-6) + 1e-9:
                fft_is_peak = False
                break

    phase_diff = abs(((float(output["phase_lag_rad"]) - phase_re + math.pi) % (2.0 * math.pi)) - math.pi)
    return {
        "coherence_bound": 0.0 <= float(output["peak_coherence"]) <= 1.0,
        "peak_freq_exact": math.isclose(float(output["peak_freq_hz"]), freq_re, rel_tol=1e-6, abs_tol=1e-9),
        "peak_coherence_exact": math.isclose(float(output["peak_coherence"]), coh_re, rel_tol=1e-5, abs_tol=1e-7),
        "phase_lag_exact": phase_diff <= 1e-5,
        "phase_lag_samples_exact": math.isclose(
            float(output["phase_lag_samples"]), lag_samp_re, rel_tol=1e-5, abs_tol=1e-7
        ),
        "fft_dominant_freq_exact": (
            fft_is_peak
            and math.isclose(float(output["fft_dominant_freq_hz"]), fft_freq_re, rel_tol=1e-6, abs_tol=1e-9)
        ),
    }


# ------------------------------------------------------------------ 2. Exact orthogonal Haar wavelets
def haar_wavelet(x: list[float]) -> dict[str, Any]:
    """Compute exact orthogonal multi-level Haar wavelet transform with Parseval check."""
    xv = _check_seq(x, min_len=2, max_len=_MAX_LEN, name="x")
    if xv is None:
        return _abstain("x must be a finite sequence of length in [2, 4096]")
    n = len(xv)
    if (n & (n - 1)) != 0:
        return _abstain(f"Haar wavelet requires power-of-2 length, got {n}")

    inv_s2 = 1.0 / math.sqrt(2.0)
    approx = list(xv)
    details: list[list[float]] = []
    level_energies: list[float] = []
    while len(approx) > 1:
        next_a: list[float] = []
        det: list[float] = []
        for i in range(0, len(approx), 2):
            a, b = approx[i], approx[i + 1]
            next_a.append((a + b) * inv_s2)
            det.append((a - b) * inv_s2)
        details.append(det)
        level_energies.append(float(sum(d * d for d in det)))
        approx = next_a

    approx_c0 = float(approx[0])
    total_energy = float(sum(v * v for v in xv))
    coeff_energy = approx_c0 * approx_c0 + sum(level_energies)
    parseval_error = abs(total_energy - coeff_energy)

    # Inverse transform to compute reconstruction error.
    rec = [approx_c0]
    for det in reversed(details):
        expanded: list[float] = []
        for a, d in zip(rec, det):
            expanded.append((a + d) * inv_s2)
            expanded.append((a - d) * inv_s2)
        rec = expanded
    max_recon_error = max(abs(a - b) for a, b in zip(xv, rec))

    output = {
        "mode": "haar_wavelet",
        "n_samples": n,
        "n_levels": len(details),
        "approx_coeff": approx_c0,
        "level_energies": level_energies,
        "total_energy": total_energy,
        "parseval_error": parseval_error,
        "max_recon_error": max_recon_error,
    }
    certificate = {
        "mode": "haar_wavelet",
        "approx_c0": approx_c0,
        "details": details,
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


def verify_haar_wavelet(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {
        "mode", "n_samples", "n_levels", "approx_coeff",
        "level_energies", "total_energy", "parseval_error", "max_recon_error",
    }
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "haar_wavelet":
        return {"shape": False}
    xv = _check_seq(spec.get("x"), min_len=2, max_len=_MAX_LEN, name="x")
    if xv is None or (len(xv) & (len(xv) - 1)) != 0:
        return {"inputs": False}
    n = len(xv)
    approx_c0 = cert.get("approx_c0")
    details = cert.get("details")
    if not _is_finite_num(approx_c0) or not isinstance(details, list):
        return {"cert_shape": False}
    if not isinstance(output["level_energies"], list) or len(output["level_energies"]) != len(details):
        return {"level_len": False}
    if (
        type(output["n_samples"]) is not int
        or type(output["n_levels"]) is not int
        or any(not _is_finite_num(v) for v in output["level_energies"])
        or any(not _is_finite_num(output[k]) for k in ("approx_coeff", "total_energy", "parseval_error", "max_recon_error"))
    ):
        return {"types": False}

    # Verify inverse Haar reconstruction independently from certificate.
    inv_s2 = 1.0 / math.sqrt(2.0)
    rec = [float(approx_c0)]
    expected_energies: list[float] = []
    for det in reversed(details):
        if not isinstance(det, list) or len(det) != len(rec) or any(not _is_finite_num(d) for d in det):
            return {"details_shape": False}
        det_f = [float(d) for d in det]
        expected_energies.append(sum(d * d for d in det_f))
        nxt: list[float] = []
        for a, d in zip(rec, det_f):
            nxt.append((a + d) * inv_s2)
            nxt.append((a - d) * inv_s2)
        rec = nxt
    expected_energies.reverse()

    if len(rec) != n:
        return {"recon_len": False}
    recon_err = max(abs(a - b) for a, b in zip(xv, rec))
    total_energy = sum(v * v for v in xv)
    coeff_energy = float(approx_c0) ** 2 + sum(expected_energies)
    parseval_err = abs(total_energy - coeff_energy)
    n_levels_exp = int(round(math.log2(n)))

    energies_match = all(
        math.isclose(float(a), b, rel_tol=1e-7, abs_tol=1e-9)
        for a, b in zip(output["level_energies"], expected_energies)
    )
    return {
        "dims_match": output["n_samples"] == n and output["n_levels"] == n_levels_exp and len(details) == n_levels_exp,
        "approx_match": math.isclose(float(output["approx_coeff"]), float(approx_c0), rel_tol=1e-7, abs_tol=1e-9),
        "energies_match": energies_match,
        "total_energy_match": math.isclose(float(output["total_energy"]), total_energy, rel_tol=1e-7, abs_tol=1e-9),
        "parseval_exact": (
            parseval_err <= 1e-7 * max(1.0, total_energy)
            and math.isclose(float(output["parseval_error"]), parseval_err, rel_tol=1e-6, abs_tol=1e-12)
        ),
        "reconstruction_exact": (
            recon_err <= 1e-9
            and math.isclose(float(output["max_recon_error"]), recon_err, rel_tol=1e-6, abs_tol=1e-12)
        ),
    }


# ------------------------------------------------------------------ 3. N-D Joseph-form Kalman filter
def kalman_filter_nd(
    F: list[list[float]],
    H: list[list[float]],
    Q: list[list[float]],
    R: list[list[float]],
    observations: list[list[float]],
    x0: list[float],
    P0: list[list[float]],
) -> dict[str, Any]:
    """Run N-D linear discrete Kalman filter with Joseph-form covariance update."""
    try:
        import numpy as np
    except ImportError as exc:
        return _dep_abstain(exc.name or "numpy")

    Fm = _check_matrix(F, max_dim=_MAX_KALMAN_DIM)
    Hm = _check_matrix(H, max_dim=_MAX_KALMAN_DIM)
    Qm = _check_matrix(Q, max_dim=_MAX_KALMAN_DIM)
    Rm = _check_matrix(R, max_dim=_MAX_KALMAN_DIM)
    P0m = _check_matrix(P0, max_dim=_MAX_KALMAN_DIM)
    x0v = _check_seq(x0, min_len=1, max_len=_MAX_KALMAN_DIM, name="x0")
    if None in (Fm, Hm, Qm, Rm, P0m, x0v):
        return _abstain("invalid Kalman matrix or vector input")
    nx = len(x0v)
    ny = len(Hm)
    if (
        len(Fm) != nx or len(Fm[0]) != nx
        or len(Hm[0]) != nx
        or len(Qm) != nx or len(Qm[0]) != nx
        or len(Rm) != ny or len(Rm[0]) != ny
        or len(P0m) != nx or len(P0m[0]) != nx
    ):
        return _abstain("incompatible Kalman matrix dimensions")
    if not isinstance(observations, (list, tuple)) or not (1 <= len(observations) <= _MAX_KALMAN_STEPS):
        return _abstain("observations must be a non-empty list up to 500 steps")
    obs_rows: list[list[float]] = []
    for z in observations:
        zv = _check_seq(z, min_len=ny, max_len=ny, name="obs")
        if zv is None:
            return _abstain("observation dimension mismatch or non-finite value")
        obs_rows.append(zv)

    Fa = np.asarray(Fm, dtype=np.float64)
    Ha = np.asarray(Hm, dtype=np.float64)
    Qa = np.asarray(Qm, dtype=np.float64)
    Ra = np.asarray(Rm, dtype=np.float64)
    Pa = np.asarray(P0m, dtype=np.float64)
    xa = np.asarray(x0v, dtype=np.float64)
    eye = np.eye(nx, dtype=np.float64)

    for name, mat in (("Q", Qa), ("R", Ra), ("P0", Pa)):
        if not np.allclose(mat, mat.T, atol=1e-9):
            return _abstain(f"{name} must be symmetric")
        if float(np.min(np.linalg.eigvalsh(0.5 * (mat + mat.T)))) < -1e-9:
            return _abstain(f"{name} must be positive semi-definite")

    log_lik = 0.0
    nis_sum = 0.0
    min_eig = float(np.min(np.linalg.eigvalsh(0.5 * (Pa + Pa.T))))
    log_2pi_ny = ny * math.log(2.0 * math.pi)
    for zv in obs_rows:
        za = np.asarray(zv, dtype=np.float64)
        x_pred = Fa @ xa
        P_pred = Fa @ Pa @ Fa.T + Qa
        innov = za - Ha @ x_pred
        S = 0.5 * ((Ha @ P_pred @ Ha.T + Ra) + (Ha @ P_pred @ Ha.T + Ra).T)
        s_eigs = np.linalg.eigvalsh(S)
        if float(np.min(s_eigs)) <= 1e-12:
            return _abstain("singular innovation covariance S")
        sign, logdet = np.linalg.slogdet(S)
        if sign <= 0:
            return _abstain("non-positive innovation determinant")
        S_inv_innov = np.linalg.solve(S, innov)
        nis = float(innov @ S_inv_innov)
        log_lik += -0.5 * (log_2pi_ny + float(logdet) + nis)
        nis_sum += nis

        K = np.linalg.solve(S, Ha @ P_pred).T
        xa = x_pred + K @ innov
        I_KH = eye - K @ Ha
        Pa = I_KH @ P_pred @ I_KH.T + K @ Ra @ K.T
        Pa = 0.5 * (Pa + Pa.T)
        step_min_eig = float(np.min(np.linalg.eigvalsh(Pa)))
        if step_min_eig < min_eig:
            min_eig = step_min_eig

    output = {
        "mode": "kalman_filter",
        "n_steps": len(obs_rows),
        "final_state": [float(v) for v in xa],
        "final_cov_diag": [float(Pa[i, i]) for i in range(nx)],
        "log_likelihood": float(log_lik),
        "mean_nis": float(nis_sum / len(obs_rows)),
        "min_cov_eig": float(min_eig),
    }
    certificate = {
        "mode": "kalman_filter",
        "dim_x": nx,
        "dim_y": ny,
        "joseph_form": True,
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


def _mat_mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    m, k, n = len(a), len(a[0]), len(b[0])
    return [[sum(a[i][p] * b[p][j] for p in range(k)) for j in range(n)] for i in range(m)]


def _mat_t(a: list[list[float]]) -> list[list[float]]:
    return [[a[i][j] for i in range(len(a))] for j in range(len(a[0]))]


def _mat_add(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [[a[i][j] + b[i][j] for j in range(len(a[0]))] for i in range(len(a))]


def _mat_vec(a: list[list[float]], v: list[float]) -> list[float]:
    return [sum(a[i][j] * v[j] for j in range(len(v))) for i in range(len(a))]


def _chol_decompose(a: list[list[float]]) -> list[list[float]] | None:
    n = len(a)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = sum(L[i][k] * L[j][k] for k in range(j))
            if i == j:
                val = a[i][i] - s
                if val <= 1e-12:
                    return None
                L[i][j] = math.sqrt(val)
            else:
                L[i][j] = (a[i][j] - s) / L[j][j]
    return L


def _chol_solve(L: list[list[float]], b: list[float]) -> list[float]:
    n = len(L)
    y = [0.0] * n
    for i in range(n):
        y[i] = (b[i] - sum(L[i][k] * y[k] for k in range(i))) / L[i][i]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (y[i] - sum(L[k][i] * x[k] for k in range(i + 1, n))) / L[i][i]
    return x


def _jacobi_min_eig(a: list[list[float]]) -> float:
    n = len(a)
    m = [list(row) for row in a]
    for _ in range(60 * n * n):
        p, q, max_off = 0, 0, 0.0
        for i in range(n):
            for j in range(i + 1, n):
                if abs(m[i][j]) > max_off:
                    max_off = abs(m[i][j])
                    p, q = i, j
        if max_off < 1e-13:
            break
        diff = m[q][q] - m[p][p]
        if abs(diff) < 1e-15:
            theta = math.pi / 4.0
        else:
            theta = 0.5 * math.atan2(2.0 * m[p][q], diff)
        c, s = math.cos(theta), math.sin(theta)
        app, aqq, apq = m[p][p], m[q][q], m[p][q]
        m[p][p] = c * c * app - 2.0 * s * c * apq + s * s * aqq
        m[q][q] = s * s * app + 2.0 * s * c * apq + c * c * aqq
        m[p][q] = 0.0
        m[q][p] = 0.0
        for i in range(n):
            if i != p and i != q:
                aip, aiq = m[i][p], m[i][q]
                m[i][p] = m[p][i] = c * aip - s * aiq
                m[i][q] = m[q][i] = s * aip + c * aiq
    return min(m[i][i] for i in range(n))


def verify_kalman_filter(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "n_steps", "final_state", "final_cov_diag", "log_likelihood", "mean_nis", "min_cov_eig"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "kalman_filter":
        return {"shape": False}
    Fm = _check_matrix(spec.get("F"), max_dim=_MAX_KALMAN_DIM)
    Hm = _check_matrix(spec.get("H"), max_dim=_MAX_KALMAN_DIM)
    Qm = _check_matrix(spec.get("Q"), max_dim=_MAX_KALMAN_DIM)
    Rm = _check_matrix(spec.get("R"), max_dim=_MAX_KALMAN_DIM)
    Pm = _check_matrix(spec.get("P0"), max_dim=_MAX_KALMAN_DIM)
    xv = _check_seq(spec.get("x0"), min_len=1, max_len=_MAX_KALMAN_DIM, name="x0")
    obs = spec.get("observations")
    if None in (Fm, Hm, Qm, Rm, Pm, xv) or not isinstance(obs, list) or not (1 <= len(obs) <= _MAX_KALMAN_STEPS):
        return {"inputs": False}
    nx, ny = len(xv), len(Hm)
    if (
        type(output["n_steps"]) is not int
        or not isinstance(output["final_state"], list) or len(output["final_state"]) != nx
        or not isinstance(output["final_cov_diag"], list) or len(output["final_cov_diag"]) != nx
        or any(not _is_finite_num(v) for v in output["final_state"])
        or any(not _is_finite_num(v) for v in output["final_cov_diag"])
        or any(not _is_finite_num(output[k]) for k in ("log_likelihood", "mean_nis", "min_cov_eig"))
    ):
        return {"types": False}

    # Pure-Python independent replay using Cholesky factorization and Joseph form.
    Ft = _mat_t(Fm)
    Ht = _mat_t(Hm)
    x = list(xv)
    P = [list(row) for row in Pm]
    log_lik = 0.0
    nis_sum = 0.0
    min_eig = _jacobi_min_eig(P)
    log_2pi_ny = ny * math.log(2.0 * math.pi)
    for z_raw in obs:
        z = _check_seq(z_raw, min_len=ny, max_len=ny, name="z")
        if z is None:
            return {"obs_shape": False}
        x_pred = _mat_vec(Fm, x)
        P_pred = _mat_add(_mat_mul(_mat_mul(Fm, P), Ft), Qm)
        hx = _mat_vec(Hm, x_pred)
        innov = [a - b for a, b in zip(z, hx)]
        S_raw = _mat_add(_mat_mul(_mat_mul(Hm, P_pred), Ht), Rm)
        S = [[0.5 * (S_raw[i][j] + S_raw[j][i]) for j in range(ny)] for i in range(ny)]
        L = _chol_decompose(S)
        if L is None:
            return {"s_pd": False}
        logdet = 2.0 * sum(math.log(L[i][i]) for i in range(ny))
        sinv_in = _chol_solve(L, innov)
        nis = sum(a * b for a, b in zip(innov, sinv_in))
        log_lik += -0.5 * (log_2pi_ny + logdet + nis)
        nis_sum += nis

        HP = _mat_mul(Hm, P_pred)
        K_cols = [_chol_solve(L, [HP[r][c] for r in range(ny)]) for c in range(nx)]
        K = [[K_cols[c][r] for r in range(ny)] for c in range(nx)]
        Kin = _mat_vec(K, innov)
        x = [a + b for a, b in zip(x_pred, Kin)]
        KH = _mat_mul(K, Hm)
        I_KH = [[(1.0 if i == j else 0.0) - KH[i][j] for j in range(nx)] for i in range(nx)]
        term1 = _mat_mul(_mat_mul(I_KH, P_pred), _mat_t(I_KH))
        term2 = _mat_mul(_mat_mul(K, Rm), _mat_t(K))
        P_raw = _mat_add(term1, term2)
        P = [[0.5 * (P_raw[i][j] + P_raw[j][i]) for j in range(nx)] for i in range(nx)]
        step_min = _jacobi_min_eig(P)
        if step_min < min_eig:
            min_eig = step_min

    return {
        "n_steps_match": output["n_steps"] == len(obs),
        "final_state_match": all(
            math.isclose(float(a), b, rel_tol=1e-6, abs_tol=1e-7) for a, b in zip(output["final_state"], x)
        ),
        "final_cov_diag_match": all(
            math.isclose(float(a), P[i][i], rel_tol=1e-6, abs_tol=1e-7)
            for i, a in enumerate(output["final_cov_diag"])
        ),
        "log_likelihood_match": math.isclose(float(output["log_likelihood"]), log_lik, rel_tol=1e-6, abs_tol=1e-7),
        "mean_nis_match": math.isclose(
            float(output["mean_nis"]), nis_sum / len(obs), rel_tol=1e-6, abs_tol=1e-7
        ),
        "min_cov_eig_match": math.isclose(float(output["min_cov_eig"]), min_eig, rel_tol=1e-5, abs_tol=1e-7),
        "psd_preserved": min_eig >= -1e-8,
    }


# ------------------------------------------------------------------ 4. Seeded SIR Particle Filter
def _pf_transition(x_arr: Any, kind: str, np_mod: Any) -> Any:
    if kind == "nonlinear_sin":
        return 0.9 * x_arr + np_mod.sin(x_arr)
    if kind == "linear_ar":
        return 0.9 * x_arr
    return x_arr


def _weighted_quantile(values: Any, weights: Any, q: float, np_mod: Any) -> float:
    order = np_mod.argsort(values)
    sv = values[order]
    sw = weights[order]
    cdf = np_mod.cumsum(sw) - 0.5 * sw
    return float(np_mod.interp(q, cdf, sv))


def particle_filter_sir(
    observations: list[float],
    *,
    n_particles: int = 256,
    process_std: float = 0.2,
    obs_std: float = 0.5,
    seed: int = 0,
    transition: str = "nonlinear_sin",
    obs_scale: float = 1.0,
    init_mean: float = 0.0,
    init_std: float = 1.0,
) -> dict[str, Any]:
    """Run seeded 1-D SIR particle filter with systematic resampling and ESS tracking."""
    try:
        import numpy as np
        from scipy.special import logsumexp
    except ImportError as exc:
        return _dep_abstain(exc.name or "scipy")

    obs = _check_seq(observations, min_len=1, max_len=_MAX_PF_STEPS, name="observations")
    if obs is None:
        return _abstain("observations must be finite sequence in [1, 200]")
    if type(n_particles) is not int or not (16 <= n_particles <= _MAX_PARTICLES):
        return _abstain("n_particles must be an integer in [16, 1024]")
    if (
        not _is_finite_num(process_std) or float(process_std) <= 0.0
        or not _is_finite_num(obs_std) or float(obs_std) <= 0.0
        or not _is_finite_num(obs_scale) or float(obs_scale) == 0.0
        or not _is_finite_num(init_mean)
        or not _is_finite_num(init_std) or float(init_std) <= 0.0
        or type(seed) is not int or not (0 <= seed <= 2**31 - 1)
        or transition not in ("nonlinear_sin", "linear_ar", "random_walk")
    ):
        return _abstain("invalid particle filter parameters")

    p_std = float(process_std)
    o_std = float(obs_std)
    o_scale = float(obs_scale)
    rng = np.random.default_rng(seed)
    particles = rng.normal(float(init_mean), float(init_std), size=n_particles)
    weights = np.full(n_particles, 1.0 / n_particles, dtype=np.float64)
    inv_2var = -0.5 / (o_std * o_std)
    log_norm_const = -0.5 * math.log(2.0 * math.pi * o_std * o_std)
    ess_values: list[float] = []
    log_evidence = 0.0

    for z in obs:
        particles = _pf_transition(particles, transition, np) + rng.normal(0.0, p_std, size=n_particles)
        diff = z - o_scale * particles
        log_lik = log_norm_const + inv_2var * (diff * diff)
        log_w_unnorm = np.log(np.maximum(weights, 1e-300)) + log_lik
        log_z = float(logsumexp(log_w_unnorm))
        log_evidence += log_z
        weights = np.exp(log_w_unnorm - log_z)
        weights /= float(np.sum(weights))

        ess = float(1.0 / np.sum(weights * weights))
        ess_values.append(ess)
        if ess < 0.5 * n_particles:
            u0 = float(rng.uniform(0.0, 1.0 / n_particles))
            positions = u0 + np.arange(n_particles, dtype=np.float64) / n_particles
            cdf = np.cumsum(weights)
            cdf[-1] = 1.0
            idx = np.searchsorted(cdf, positions)
            particles = particles[idx]
            weights = np.full(n_particles, 1.0 / n_particles, dtype=np.float64)

    final_mean = float(np.sum(weights * particles))
    p05 = _weighted_quantile(particles, weights, 0.05, np)
    p50 = _weighted_quantile(particles, weights, 0.50, np)
    p95 = _weighted_quantile(particles, weights, 0.95, np)

    output = {
        "mode": "particle_filter",
        "n_steps": len(obs),
        "final_mean": final_mean,
        "final_p05": p05,
        "final_p50": p50,
        "final_p95": p95,
        "min_ess": float(min(ess_values)),
        "mean_ess": float(sum(ess_values) / len(ess_values)),
        "log_evidence": float(log_evidence),
    }
    certificate = {
        "mode": "particle_filter",
        "seed": seed,
        "n_particles": n_particles,
        "process_std": p_std,
        "obs_std": o_std,
        "transition": transition,
        "obs_scale": o_scale,
        "init_mean": float(init_mean),
        "init_std": float(init_std),
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


def verify_particle_filter(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {
        "mode", "n_steps", "final_mean", "final_p05", "final_p50",
        "final_p95", "min_ess", "mean_ess", "log_evidence",
    }
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "particle_filter":
        return {"shape": False}
    if type(output["n_steps"]) is not int or any(not _is_finite_num(output[k]) for k in req - {"mode", "n_steps"}):
        return {"types": False}
    try:
        import numpy as np
    except ImportError:
        return {"dependency_available": False}

    obs = _check_seq(spec.get("observations"), min_len=1, max_len=_MAX_PF_STEPS, name="observations")
    if obs is None:
        return {"inputs": False}
    n_particles = spec.get("n_particles", 256)
    seed = spec.get("seed", 0)
    p_std = spec.get("process_std", 0.2)
    o_std = spec.get("obs_std", 0.5)
    transition = spec.get("transition", "nonlinear_sin")
    o_scale = spec.get("obs_scale", 1.0)
    init_mean = spec.get("init_mean", 0.0)
    init_std = spec.get("init_std", 1.0)
    if (
        cert.get("seed") != seed
        or cert.get("n_particles") != n_particles
        or cert.get("transition") != transition
        or not _is_finite_num(p_std) or not _is_finite_num(o_std)
        or not _is_finite_num(o_scale) or not _is_finite_num(init_mean) or not _is_finite_num(init_std)
    ):
        return {"cert_bound": False}

    # Independent replay (separate logsumexp & quantile computation).
    rng = np.random.default_rng(int(seed))
    x = rng.normal(float(init_mean), float(init_std), size=int(n_particles))
    w = np.full(int(n_particles), 1.0 / int(n_particles), dtype=np.float64)
    ess_list: list[float] = []
    log_ev = 0.0
    for z in obs:
        if transition == "nonlinear_sin":
            x = 0.9 * x + np.sin(x)
        elif transition == "linear_ar":
            x = 0.9 * x
        x = x + rng.normal(0.0, float(p_std), size=int(n_particles))
        lw = np.log(np.maximum(w, 1e-300)) - 0.5 * math.log(2.0 * math.pi * float(o_std) ** 2) - 0.5 * (
            ((z - float(o_scale) * x) / float(o_std)) ** 2
        )
        m = float(np.max(lw))
        lz = m + math.log(float(np.sum(np.exp(lw - m))))
        log_ev += lz
        w = np.exp(lw - lz)
        w = w / float(np.sum(w))
        ess = 1.0 / float(np.sum(w * w))
        ess_list.append(ess)
        if ess < 0.5 * int(n_particles):
            u0 = float(rng.uniform(0.0, 1.0 / int(n_particles)))
            u = u0 + np.arange(int(n_particles), dtype=np.float64) / int(n_particles)
            c = np.cumsum(w)
            c[-1] = 1.0
            x = x[np.searchsorted(c, u)]
            w = np.full(int(n_particles), 1.0 / int(n_particles), dtype=np.float64)

    mean_re = float(np.sum(w * x))
    order = np.argsort(x)
    sx, sw = x[order], w[order]
    cdf = np.cumsum(sw) - 0.5 * sw
    p05_re = float(np.interp(0.05, cdf, sx))
    p50_re = float(np.interp(0.50, cdf, sx))
    p95_re = float(np.interp(0.95, cdf, sx))
    min_ess_re = min(ess_list)
    mean_ess_re = sum(ess_list) / len(ess_list)

    return {
        "n_steps_match": output["n_steps"] == len(obs),
        "ess_bounds": 1.0 - 1e-6 <= float(output["min_ess"]) <= float(output["mean_ess"]) <= int(n_particles) + 1e-6,
        "quantile_order": float(output["final_p05"]) <= float(output["final_p50"]) <= float(output["final_p95"]),
        "mean_match": math.isclose(float(output["final_mean"]), mean_re, rel_tol=1e-6, abs_tol=1e-8),
        "p05_match": math.isclose(float(output["final_p05"]), p05_re, rel_tol=1e-6, abs_tol=1e-8),
        "p50_match": math.isclose(float(output["final_p50"]), p50_re, rel_tol=1e-6, abs_tol=1e-8),
        "p95_match": math.isclose(float(output["final_p95"]), p95_re, rel_tol=1e-6, abs_tol=1e-8),
        "min_ess_match": math.isclose(float(output["min_ess"]), min_ess_re, rel_tol=1e-6, abs_tol=1e-8),
        "mean_ess_match": math.isclose(float(output["mean_ess"]), mean_ess_re, rel_tol=1e-6, abs_tol=1e-8),
        "log_evidence_match": math.isclose(float(output["log_evidence"]), log_ev, rel_tol=1e-6, abs_tol=1e-8),
    }


def analyze_spectral_latent(mode: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Dispatch helper for #24 spectral & latent-state tracking."""
    if not isinstance(spec, dict):
        return _abstain("spec must be a dict")
    if mode == "spectral_coherence":
        return spectral_coherence(
            spec.get("x"), spec.get("y"),
            fs=spec.get("fs", 1.0), nperseg=spec.get("nperseg"),
        )
    if mode == "haar_wavelet":
        return haar_wavelet(spec.get("x"))
    if mode == "kalman_filter":
        return kalman_filter_nd(
            spec.get("F"), spec.get("H"), spec.get("Q"), spec.get("R"),
            spec.get("observations"), spec.get("x0"), spec.get("P0"),
        )
    if mode == "particle_filter":
        return particle_filter_sir(
            spec.get("observations"),
            n_particles=spec.get("n_particles", 256),
            process_std=spec.get("process_std", 0.2),
            obs_std=spec.get("obs_std", 0.5),
            seed=spec.get("seed", 0),
            transition=spec.get("transition", "nonlinear_sin"),
            obs_scale=spec.get("obs_scale", 1.0),
            init_mean=spec.get("init_mean", 0.0),
            init_std=spec.get("init_std", 1.0),
        )
    return _abstain(f"unsupported spectral_kalman mode: {mode!r}")
