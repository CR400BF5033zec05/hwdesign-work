from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Optional, Sequence


# ============================================================
# Fixed-point / protocol choices
# ============================================================

# I/Q:
# signed 16-bit Q1.14
IQ_FRAC_BITS = 14
IQ_SCALE = 1 << IQ_FRAC_BITS
IQ_MIN_RAW = -(1 << 15)
IQ_MAX_RAW = (1 << 15) - 1

# Constellation-error values:
# unsigned Q5.28
#
# eI and eQ retain 14 fractional bits.
# Squaring produces 28 fractional bits.
# eI^2 + eQ^2 requires up to 5 integer bits.
ERR_FRAC_BITS = 28
ERR_SCALE = 1 << ERR_FRAC_BITS
ERR_MAX_RAW = (1 << 33) - 1

# Maximum observation-window size chosen by the implementation.
MAX_NSAMP = 1024

# TX power code:
# signed 16-bit integer, 0.1 dBm per code.
POWER_MIN_RAW = -(1 << 15)
POWER_MAX_RAW = (1 << 15) - 1

# power_step:
# unsigned 16-bit integer, 0.1 dB per code.
POWER_STEP_MAX = (1 << 16) - 1


# ============================================================
# Protocol enums
# ============================================================

class ErrorCode(IntEnum):
    NO_ERROR = 0
    PROCESS_BEFORE_CONFIG = 1
    ZERO_LENGTH_PROCESS = 2
    EARLY_TLAST = 3
    MISSING_TLAST = 4
    UNKNOWN_COMMAND = 5
    INVALID_CONFIG_POWER_STEP = 6
    INVALID_CONFIG_POWER_RANGE = 7
    INVALID_CONFIG_CLIP_THRESHOLD = 8
    INVALID_CONFIG_NSAMP_LIMIT = 9


class Decision(IntEnum):
    PASS = 0
    FAIL = 1


# ============================================================
# Data structures
# ============================================================

@dataclass(frozen=True)
class Config:
    initial_power_code: int
    minimum_power_code: int
    power_step: int

    # Unsigned Q5.28
    error_threshold_raw: int

    # Signed Q1.14, but must be positive.
    clipping_threshold_raw: int

    max_clip_count: int


@dataclass(frozen=True)
class IQSample:
    # All four fields are signed 16-bit Q1.14 raw integers.
    i_ref_raw: int
    q_ref_raw: int
    i_meas_raw: int
    q_meas_raw: int


@dataclass(frozen=True)
class ProcessResult:
    tx_id: int

    # Unsigned Q5.28
    mean_error_raw: int

    clip_count: int
    decision: Decision

    # Signed integer, units of 0.1 dBm
    current_power_code: int


@dataclass(frozen=True)
class Status:
    halted: bool
    error: ErrorCode
    offending_tx_id: Optional[int]


# ============================================================
# Range checking
# ============================================================

def _check_int(name: str, value: int) -> None:
    if not isinstance(value, int):
        raise TypeError(
            f"{name} must be int, got {type(value).__name__}"
        )


def _check_iq_raw(name: str, value: int) -> None:
    _check_int(name, value)

    if not (IQ_MIN_RAW <= value <= IQ_MAX_RAW):
        raise ValueError(
            f"{name}={value} is outside signed 16-bit "
            f"Q1.14 raw range [{IQ_MIN_RAW}, {IQ_MAX_RAW}]"
        )


def _check_error_raw(name: str, value: int) -> None:
    _check_int(name, value)

    if not (0 <= value <= ERR_MAX_RAW):
        raise ValueError(
            f"{name}={value} is outside unsigned Q5.28 "
            f"raw range [0, {ERR_MAX_RAW}]"
        )


def _check_power_code(name: str, value: int) -> None:
    _check_int(name, value)

    if not (POWER_MIN_RAW <= value <= POWER_MAX_RAW):
        raise ValueError(
            f"{name}={value} is outside signed 16-bit range "
            f"[{POWER_MIN_RAW}, {POWER_MAX_RAW}]"
        )


# ============================================================
# Convenience conversion functions
# ============================================================

def q1_14_from_float(value: float) -> int:
    """
    Convert a Python number into signed Q1.14.

    This helper is only for constructing readable test vectors.

    Conversion rule:
      - round to nearest
      - ties away from zero
      - saturate to signed 16-bit Q1.14
    """

    scaled = value * IQ_SCALE

    if scaled >= 0:
        raw = int(scaled + 0.5)
    else:
        raw = int(scaled - 0.5)

    return max(
        IQ_MIN_RAW,
        min(IQ_MAX_RAW, raw),
    )


def q1_14_to_float(raw: int) -> float:
    _check_iq_raw("raw", raw)
    return raw / IQ_SCALE


def q5_28_from_float(value: float) -> int:
    """
    Convert a non-negative Python number into unsigned Q5.28.

    Used mainly for readable error-threshold construction.

    Conversion rule:
      - round to nearest
      - ties away from zero
      - saturate to unsigned Q5.28
    """

    if value < 0:
        raise ValueError(
            "Q5.28 error values must be non-negative"
        )

    scaled = value * ERR_SCALE
    raw = int(scaled + 0.5)

    return max(
        0,
        min(ERR_MAX_RAW, raw),
    )


def q5_28_to_float(raw: int) -> float:
    _check_error_raw("raw", raw)
    return raw / ERR_SCALE


def power_code_to_dbm(power_code: int) -> float:
    """
    power_code is in units of 0.1 dBm.

    Example:
        250 -> 25.0 dBm
        -50 -> -5.0 dBm
    """

    _check_power_code(
        "power_code",
        power_code,
    )

    return power_code / 10.0


# ============================================================
# Exact arithmetic helpers
# ============================================================

def round_div_nearest_ties_away_from_zero(
    numer: int,
    denom: int,
) -> int:
    """
    Integer division using:
        round-to-nearest,
        ties away from zero.

    The PA controller's mean_error is always non-negative,
    but this helper implements the general signed rule.
    """

    if denom <= 0:
        raise ValueError(
            "denom must be > 0"
        )

    sign = -1 if numer < 0 else 1

    n = abs(numer)

    quotient, remainder = divmod(
        n,
        denom,
    )

    # >= implements ties-away-from-zero.
    if 2 * remainder >= denom:
        quotient += 1

    return sign * quotient


def sample_error_raw(
    sample: IQSample,
) -> int:
    """
    Calculate:

        eI = I_meas - I_ref
        eQ = Q_meas - Q_ref

        error_sample = eI^2 + eQ^2

    Input representation:
        Q1.14

    Difference:
        signed, 14 fractional bits

    Squared result:
        28 fractional bits

    error_sample representation:
        unsigned Q5.28
    """

    _check_iq_raw(
        "i_ref_raw",
        sample.i_ref_raw,
    )

    _check_iq_raw(
        "q_ref_raw",
        sample.q_ref_raw,
    )

    _check_iq_raw(
        "i_meas_raw",
        sample.i_meas_raw,
    )

    _check_iq_raw(
        "q_meas_raw",
        sample.q_meas_raw,
    )

    e_i = (
        sample.i_meas_raw
        - sample.i_ref_raw
    )

    e_q = (
        sample.q_meas_raw
        - sample.q_ref_raw
    )

    error_sample = (
        e_i * e_i
        + e_q * e_q
    )

    if not (
        0
        <= error_sample
        <= ERR_MAX_RAW
    ):
        raise OverflowError(
            f"sample error {error_sample} "
            f"does not fit Q5.28"
        )

    return error_sample


def sample_is_clipped(
    sample: IQSample,
    clipping_threshold_raw: int,
) -> bool:
    """
    A complex sample is clipped if either:

        abs(I_meas) >= threshold

    OR:

        abs(Q_meas) >= threshold

    The sample is counted only once even if both components
    exceed the threshold.
    """

    _check_iq_raw(
        "i_meas_raw",
        sample.i_meas_raw,
    )

    _check_iq_raw(
        "q_meas_raw",
        sample.q_meas_raw,
    )

    _check_iq_raw(
        "clipping_threshold_raw",
        clipping_threshold_raw,
    )

    if clipping_threshold_raw <= 0:
        raise ValueError(
            "clipping_threshold_raw must be positive"
        )

    return (
        abs(sample.i_meas_raw)
        >= clipping_threshold_raw
        or
        abs(sample.q_meas_raw)
        >= clipping_threshold_raw
    )


# ============================================================
# Golden model
# ============================================================

class PAControllerGoldenModel:
    """
    Bit-exact command-level golden model for the adaptive
    QAM PA power-backoff controller.

    Persistent state within one activation:
      - configuration
      - configuration-valid flag
      - current_power_code

    Reset by start_activation():
      - configuration
      - current_power_code
      - halted
      - error
      - offending transaction ID
    """

    def __init__(self) -> None:
        self.start_activation()

    def start_activation(self) -> None:
        """
        Start a completely fresh accelerator activation.
        """

        self._config: Optional[Config] = None
        self._configured = False

        self.current_power_code: Optional[int] = None

        self.halted = False
        self.error = ErrorCode.NO_ERROR
        self.offending_tx_id: Optional[int] = None

    @property
    def status(self) -> Status:
        return Status(
            halted=self.halted,
            error=self.error,
            offending_tx_id=self.offending_tx_id,
        )

    @property
    def configured(self) -> bool:
        return self._configured

    def _halt(
        self,
        code: ErrorCode,
        tx_id: Optional[int],
    ) -> None:

        self.halted = True
        self.error = code
        self.offending_tx_id = tx_id

    # --------------------------------------------------------
    # CONFIG
    # --------------------------------------------------------

    def configure(
        self,
        cfg: Config,
    ) -> bool:
        """
        Execute CONFIG.

        Returns:
            True  -> configuration accepted
            False -> fatal CONFIG error
        """

        if self.halted:
            return False

        _check_power_code(
            "initial_power_code",
            cfg.initial_power_code,
        )

        _check_power_code(
            "minimum_power_code",
            cfg.minimum_power_code,
        )

        _check_int(
            "power_step",
            cfg.power_step,
        )

        _check_error_raw(
            "error_threshold_raw",
            cfg.error_threshold_raw,
        )

        _check_iq_raw(
            "clipping_threshold_raw",
            cfg.clipping_threshold_raw,
        )

        _check_int(
            "max_clip_count",
            cfg.max_clip_count,
        )

        if (
            cfg.power_step <= 0
            or
            cfg.power_step > POWER_STEP_MAX
        ):
            self._halt(
                ErrorCode.INVALID_CONFIG_POWER_STEP,
                None,
            )

            return False

        if (
            cfg.minimum_power_code
            >
            cfg.initial_power_code
        ):
            self._halt(
                ErrorCode.INVALID_CONFIG_POWER_RANGE,
                None,
            )

            return False

        if cfg.clipping_threshold_raw <= 0:
            self._halt(
                ErrorCode.INVALID_CONFIG_CLIP_THRESHOLD,
                None,
            )

            return False

        if not (
            0
            <= cfg.max_clip_count
            <= MAX_NSAMP
        ):
            self._halt(
                ErrorCode.INVALID_CONFIG_NSAMP_LIMIT,
                None,
            )

            return False

        # Successful CONFIG replaces old configuration
        # and resets requested TX power.
        self._config = cfg
        self._configured = True

        self.current_power_code = (
            cfg.initial_power_code
        )

        return True

    # --------------------------------------------------------
    # PROCESS
    # --------------------------------------------------------

    def process(
        self,
        tx_id: int,
        nsamp: int,
        samples: Sequence[IQSample],
        *,
        tlast_index: Optional[int],
    ) -> Optional[ProcessResult]:
        """
        Execute one PROCESS command.

        Parameters
        ----------
        tx_id:
            Transaction ID.

        nsamp:
            Number of expected complex samples.

        samples:
            Available sample records.

        tlast_index:
            Zero-based sample index carrying TLAST.

            Example for nsamp=4:
                tlast_index=3 -> correct
                tlast_index=1 -> early TLAST
                tlast_index=None -> missing TLAST

        The function does not consume samples after an early
        framing error, matching the prompt's immediate-halt rule.
        """

        if self.halted:
            return None

        _check_int(
            "tx_id",
            tx_id,
        )

        _check_int(
            "nsamp",
            nsamp,
        )

        # PROCESS before CONFIG.
        if (
            not self._configured
            or
            self._config is None
        ):
            self._halt(
                ErrorCode.PROCESS_BEFORE_CONFIG,
                tx_id,
            )

            return None

        # nsamp = 0 is explicitly invalid.
        if nsamp == 0:
            self._halt(
                ErrorCode.ZERO_LENGTH_PROCESS,
                tx_id,
            )

            return None

        # Chosen implementation maximum.
        if (
            nsamp < 0
            or
            nsamp > MAX_NSAMP
        ):
            self._halt(
                ErrorCode.INVALID_CONFIG_NSAMP_LIMIT,
                tx_id,
            )

            return None

        # ----------------------------------------------------
        # Stream framing checks
        # ----------------------------------------------------

        # TLAST before the expected final sample.
        if (
            tlast_index is not None
            and
            tlast_index < nsamp - 1
        ):
            self._halt(
                ErrorCode.EARLY_TLAST,
                tx_id,
            )

            return None

        # Final expected sample does not contain TLAST.
        if tlast_index != nsamp - 1:
            self._halt(
                ErrorCode.MISSING_TLAST,
                tx_id,
            )

            return None

        if len(samples) < nsamp:
            self._halt(
                ErrorCode.MISSING_TLAST,
                tx_id,
            )

            return None

        cfg = self._config

        # ----------------------------------------------------
        # Per-window state
        # ----------------------------------------------------

        error_sum = 0
        clip_count = 0

        for sample in samples[:nsamp]:

            error_sum += sample_error_raw(
                sample
            )

            if sample_is_clipped(
                sample,
                cfg.clipping_threshold_raw,
            ):
                clip_count += 1

        # 33-bit worst-case per sample
        # + log2(1024)=10 accumulation bits
        # -> fits in unsigned 43 bits.
        if error_sum >= (1 << 43):
            raise OverflowError(
                "error_sum exceeded expected "
                "43-bit accumulator"
            )

        # ----------------------------------------------------
        # Mean squared constellation error
        # ----------------------------------------------------

        mean_error_raw = (
            round_div_nearest_ties_away_from_zero(
                error_sum,
                nsamp,
            )
        )

        # Legal data should not exceed this, but keep the
        # output explicitly saturated.
        if mean_error_raw > ERR_MAX_RAW:
            mean_error_raw = ERR_MAX_RAW

        # ----------------------------------------------------
        # PASS / FAIL
        # ----------------------------------------------------

        failed = (
            mean_error_raw
            >
            cfg.error_threshold_raw
            or
            clip_count
            >
            cfg.max_clip_count
        )

        if failed:

            assert (
                self.current_power_code
                is not None
            )

            candidate_power_code = (
                self.current_power_code
                - cfg.power_step
            )

            # Saturate at configured minimum.
            self.current_power_code = max(
                cfg.minimum_power_code,
                candidate_power_code,
            )

            decision = Decision.FAIL

        else:

            decision = Decision.PASS

        assert (
            self.current_power_code
            is not None
        )

        return ProcessResult(
            tx_id=tx_id,
            mean_error_raw=mean_error_raw,
            clip_count=clip_count,
            decision=decision,
            current_power_code=(
                self.current_power_code
            ),
        )

    # --------------------------------------------------------
    # Unknown command
    # --------------------------------------------------------

    def unknown_command(
        self,
        tx_id: Optional[int] = None,
    ) -> None:

        if not self.halted:

            self._halt(
                ErrorCode.UNKNOWN_COMMAND,
                tx_id,
            )

    # --------------------------------------------------------
    # END
    # --------------------------------------------------------

    def end(self) -> None:
        """
        END produces no PROCESS response.

        No additional state mutation is required by the
        command-level golden model.
        """

        return