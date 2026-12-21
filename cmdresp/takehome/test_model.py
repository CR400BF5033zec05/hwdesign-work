from golden_model import (
    Config,
    Decision,
    ErrorCode,
    IQSample,
    MAX_NSAMP,
    PAControllerGoldenModel,
    q1_14_from_float,
    q5_28_from_float,
)


# ============================================================
# Test-vector helpers
# ============================================================

def s(
    i_ref,
    q_ref,
    i_meas,
    q_meas,
):
    """
    Construct one IQSample using readable normalized values.
    """

    return IQSample(
        q1_14_from_float(i_ref),
        q1_14_from_float(q_ref),
        q1_14_from_float(i_meas),
        q1_14_from_float(q_meas),
    )


def cfg(
    *,
    initial=250,
    minimum=180,
    step=5,
    error_threshold=0.01,
    clip_threshold=1.5,
    max_clip_count=0,
):
    """
    Default CONFIG:

        initial power = 25.0 dBm
        minimum       = 18.0 dBm
        step          = 0.5 dB
    """

    return Config(
        initial_power_code=initial,
        minimum_power_code=minimum,
        power_step=step,

        error_threshold_raw=(
            q5_28_from_float(
                error_threshold
            )
        ),

        clipping_threshold_raw=(
            q1_14_from_float(
                clip_threshold
            )
        ),

        max_clip_count=max_clip_count,
    )


def assert_status(
    model,
    halted,
    error,
    tx_id,
):
    status = model.status

    assert status.halted is halted
    assert status.error == error
    assert status.offending_tx_id == tx_id


def run_test(
    name,
    fn,
):
    fn()

    print(
        f"{name:<48} PASS"
    )


# ============================================================
# Test A
# Perfect constellation
# ============================================================

def test_a_perfect_constellation():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg()
    )

    samples = [
        s(
            0.25,
            0.25,
            0.25,
            0.25,
        ),

        s(
            -0.75,
            0.25,
            -0.75,
            0.25,
        ),

        s(
            0.75,
            -0.75,
            0.75,
            -0.75,
        ),

        s(
            -0.25,
            -0.25,
            -0.25,
            -0.25,
        ),
    ]

    result = model.process(
        1,
        4,
        samples,
        tlast_index=3,
    )

    assert result is not None

    assert result.mean_error_raw == 0
    assert result.clip_count == 0
    assert result.decision == Decision.PASS

    # 250 = 25.0 dBm
    assert result.current_power_code == 250


# ============================================================
# Test B
# Small acceptable error
# Independently hand checked
# ============================================================

def test_b_small_acceptable_error_hand_checked():

    model = PAControllerGoldenModel()

    # Every sample has:
    #
    # eI = +1/16
    # eQ = -1/16
    #
    # error_sample
    #   = (1/16)^2 + (1/16)^2
    #   = 1/256 + 1/256
    #   = 1/128
    #   = 0.0078125
    #
    # All samples have identical error, therefore:
    #
    # mean_error = 1/128
    #            = 0.0078125
    #
    # threshold = 0.01
    #
    # therefore PASS.

    threshold = 0.01

    assert model.configure(
        cfg(
            error_threshold=threshold,
        )
    )

    samples = [
        s(
            0.25,
            0.25,
            0.3125,
            0.1875,
        ),

        s(
            -0.75,
            0.25,
            -0.6875,
            0.1875,
        ),

        s(
            0.75,
            -0.75,
            0.8125,
            -0.8125,
        ),

        s(
            -0.25,
            -0.25,
            -0.1875,
            -0.3125,
        ),
    ]

    result = model.process(
        2,
        4,
        samples,
        tlast_index=3,
    )

    assert result is not None

    expected_mean = (
        q5_28_from_float(
            1 / 128
        )
    )

    assert (
        result.mean_error_raw
        ==
        expected_mean
    )

    assert (
        result.mean_error_raw
        <
        q5_28_from_float(
            threshold
        )
    )

    assert result.clip_count == 0

    assert (
        result.decision
        ==
        Decision.PASS
    )

    assert (
        result.current_power_code
        ==
        250
    )


# ============================================================
# Test C
# Excessive constellation error
# Independently hand checked
# ============================================================

def test_c_excessive_error_hand_checked():

    model = PAControllerGoldenModel()

    # Every sample has:
    #
    # eI = +1/4
    # eQ = 0
    #
    # error_sample
    #   = (1/4)^2
    #   = 1/16
    #   = 0.0625
    #
    # mean_error = 0.0625
    #
    # configured threshold = 0.05
    #
    # therefore FAIL.
    #
    # Power:
    #   initial = 250 = 25.0 dBm
    #   step    =   5 = 0.5 dB
    #
    # result:
    #   245 = 24.5 dBm

    assert model.configure(
        cfg(
            error_threshold=0.05,
        )
    )

    samples = [
        s(
            0.25,
            0.25,
            0.50,
            0.25,
        ),

        s(
            -0.75,
            0.25,
            -0.50,
            0.25,
        ),

        s(
            0.75,
            -0.75,
            1.00,
            -0.75,
        ),

        s(
            -0.25,
            -0.25,
            0.00,
            -0.25,
        ),
    ]

    result = model.process(
        3,
        4,
        samples,
        tlast_index=3,
    )

    assert result is not None

    assert (
        result.mean_error_raw
        ==
        q5_28_from_float(
            1 / 16
        )
    )

    assert (
        result.decision
        ==
        Decision.FAIL
    )

    assert (
        result.current_power_code
        ==
        245
    )


# ============================================================
# Test D
# Clipping
# ============================================================

def test_d_clipping_counts_complex_sample_once():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg(
            error_threshold=1.0,
            clip_threshold=1.0,
            max_clip_count=1,
        )
    )

    samples = [

        # Both I and Q meet/exceed threshold.
        # Must count as ONE clipped complex sample.
        s(
            0.0,
            0.0,
            1.0,
            1.25,
        ),

        # One clipped complex sample.
        s(
            0.0,
            0.0,
            -1.125,
            0.0,
        ),

        # Not clipped.
        s(
            0.0,
            0.0,
            0.25,
            0.25,
        ),
    ]

    result = model.process(
        4,
        3,
        samples,
        tlast_index=2,
    )

    assert result is not None

    assert result.clip_count == 2

    # max_clip_count = 1
    # 2 > 1 => FAIL
    assert (
        result.decision
        ==
        Decision.FAIL
    )

    assert (
        result.current_power_code
        ==
        245
    )


# ============================================================
# Test E
# Repeated power backoff
# ============================================================

def test_e_repeated_power_backoff_then_pass():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg(
            error_threshold=0.01,
            step=5,
        )
    )

    failing = [
        s(
            0.0,
            0.0,
            0.25,
            0.0,
        )
    ]

    passing = [
        s(
            0.25,
            -0.25,
            0.25,
            -0.25,
        )
    ]

    r1 = model.process(
        10,
        1,
        failing,
        tlast_index=0,
    )

    r2 = model.process(
        11,
        1,
        failing,
        tlast_index=0,
    )

    r3 = model.process(
        12,
        1,
        failing,
        tlast_index=0,
    )

    r4 = model.process(
        13,
        1,
        passing,
        tlast_index=0,
    )

    assert [
        r1.current_power_code,
        r2.current_power_code,
        r3.current_power_code,
        r4.current_power_code,
    ] == [
        245,  # 24.5 dBm
        240,  # 24.0 dBm
        235,  # 23.5 dBm
        235,  # PASS -> unchanged
    ]


# ============================================================
# Test F
# Minimum-power saturation
# ============================================================

def test_f_minimum_power_saturation():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg(
            initial=190,
            minimum=180,
            step=7,
            error_threshold=0.0,
        )
    )

    failing = [
        s(
            0.0,
            0.0,
            0.25,
            0.0,
        )
    ]

    r1 = model.process(
        20,
        1,
        failing,
        tlast_index=0,
    )

    r2 = model.process(
        21,
        1,
        failing,
        tlast_index=0,
    )

    r3 = model.process(
        22,
        1,
        failing,
        tlast_index=0,
    )

    # 19.0 - 0.7 = 18.3 dBm
    assert r1.current_power_code == 183

    # Next nominal value would be 17.6 dBm,
    # but minimum is 18.0 dBm.
    assert r2.current_power_code == 180

    # Must remain saturated at minimum.
    assert r3.current_power_code == 180


# ============================================================
# Test G
# Reconfiguration
# ============================================================

def test_g_reconfiguration_resets_power_and_thresholds():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg(
            initial=250,
            minimum=180,
            step=5,
            error_threshold=0.01,
        )
    )

    failing = [
        s(
            0.0,
            0.0,
            0.25,
            0.0,
        )
    ]

    r1 = model.process(
        30,
        1,
        failing,
        tlast_index=0,
    )

    assert (
        r1.current_power_code
        ==
        245
    )

    # Second CONFIG:
    # - replaces thresholds
    # - replaces minimum
    # - replaces step
    # - resets current power to 230
    assert model.configure(
        cfg(
            initial=230,
            minimum=150,
            step=10,
            error_threshold=0.10,
        )
    )

    r2 = model.process(
        31,
        1,
        failing,
        tlast_index=0,
    )

    # Error is now allowed by the looser threshold.
    assert (
        r2.decision
        ==
        Decision.PASS
    )

    assert (
        r2.current_power_code
        ==
        230
    )


# ============================================================
# Test H
# Equality boundaries
# ============================================================

def test_h_boundary_equality_is_acceptable():

    # --------------------------------------------------------
    # mean_error == threshold
    # --------------------------------------------------------

    model1 = PAControllerGoldenModel()

    exact_error = 1 / 16

    assert model1.configure(
        cfg(
            error_threshold=exact_error,
        )
    )

    sample = [
        s(
            0.0,
            0.0,
            0.25,
            0.0,
        )
    ]

    r1 = model1.process(
        40,
        1,
        sample,
        tlast_index=0,
    )

    assert (
        r1.mean_error_raw
        ==
        q5_28_from_float(
            exact_error
        )
    )

    # Equality must PASS.
    assert (
        r1.decision
        ==
        Decision.PASS
    )

    assert (
        r1.current_power_code
        ==
        250
    )

    # --------------------------------------------------------
    # clip_count == max_clip_count
    # --------------------------------------------------------

    model2 = PAControllerGoldenModel()

    assert model2.configure(
        cfg(
            error_threshold=10.0,
            clip_threshold=1.0,
            max_clip_count=1,
        )
    )

    samples = [

        # clipped
        s(
            0.0,
            0.0,
            1.0,
            0.0,
        ),

        # not clipped
        s(
            0.0,
            0.0,
            0.25,
            0.0,
        ),
    ]

    r2 = model2.process(
        41,
        2,
        samples,
        tlast_index=1,
    )

    assert r2.clip_count == 1

    # Equality must PASS.
    assert (
        r2.decision
        ==
        Decision.PASS
    )


# ============================================================
# Test I
# Negative TX-power representation
# ============================================================

def test_i_negative_power_code():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg(
            initial=0,
            minimum=-50,
            step=30,
            error_threshold=0.0,
        )
    )

    failing = [
        s(
            0.0,
            0.0,
            0.25,
            0.0,
        )
    ]

    r1 = model.process(
        50,
        1,
        failing,
        tlast_index=0,
    )

    r2 = model.process(
        51,
        1,
        failing,
        tlast_index=0,
    )

    r3 = model.process(
        52,
        1,
        failing,
        tlast_index=0,
    )

    # -30 = -3.0 dBm
    assert (
        r1.current_power_code
        ==
        -30
    )

    # Saturates at -50 = -5.0 dBm.
    assert (
        r2.current_power_code
        ==
        -50
    )

    assert (
        r3.current_power_code
        ==
        -50
    )


# ============================================================
# Explicit rounding test
# ============================================================

def test_rounding_mean_error_ties_away_from_zero():

    model = PAControllerGoldenModel()

    assert model.configure(
        Config(
            initial_power_code=250,
            minimum_power_code=180,
            power_step=5,

            error_threshold_raw=100,

            clipping_threshold_raw=(
                q1_14_from_float(
                    1.5
                )
            ),

            max_clip_count=0,
        )
    )

    # Raw-value construction is deliberate.
    #
    # Sample 1:
    #   eI = 1 raw LSB
    #   eQ = 0
    #   error = 1
    #
    # Sample 2:
    #   error = 0
    #
    # error_sum = 1
    # nsamp = 2
    #
    # exact mean = 0.5 raw units
    #
    # round-nearest, ties-away-from-zero
    # gives 1 raw unit.

    samples = [
        IQSample(
            0,
            0,
            1,
            0,
        ),

        IQSample(
            0,
            0,
            0,
            0,
        ),
    ]

    result = model.process(
        60,
        2,
        samples,
        tlast_index=1,
    )

    assert result.mean_error_raw == 1


# ============================================================
# Protocol/error tests
# ============================================================

def test_process_before_config():

    model = PAControllerGoldenModel()

    result = model.process(
        70,
        1,
        [
            s(
                0,
                0,
                0,
                0,
            )
        ],
        tlast_index=0,
    )

    assert result is None

    assert_status(
        model,
        True,
        ErrorCode.PROCESS_BEFORE_CONFIG,
        70,
    )


def test_zero_length_process():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg()
    )

    result = model.process(
        71,
        0,
        [],
        tlast_index=None,
    )

    assert result is None

    assert_status(
        model,
        True,
        ErrorCode.ZERO_LENGTH_PROCESS,
        71,
    )


def test_early_tlast():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg()
    )

    samples = [
        s(0, 0, 0, 0),
        s(0, 0, 0, 0),
        s(0, 0, 0, 0),
        s(0, 0, 0, 0),
    ]

    # Expected TLAST is index 3.
    # Instead it arrives on index 1.
    result = model.process(
        72,
        4,
        samples,
        tlast_index=1,
    )

    assert result is None

    assert_status(
        model,
        True,
        ErrorCode.EARLY_TLAST,
        72,
    )


def test_missing_tlast():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg()
    )

    samples = [
        s(0, 0, 0, 0),
        s(0, 0, 0, 0),
    ]

    result = model.process(
        73,
        2,
        samples,
        tlast_index=None,
    )

    assert result is None

    assert_status(
        model,
        True,
        ErrorCode.MISSING_TLAST,
        73,
    )


def test_invalid_config_zero_power_step():

    model = PAControllerGoldenModel()

    success = model.configure(
        cfg(
            step=0,
        )
    )

    assert not success

    assert_status(
        model,
        True,
        ErrorCode.INVALID_CONFIG_POWER_STEP,
        None,
    )


def test_invalid_config_minimum_above_initial():

    model = PAControllerGoldenModel()

    success = model.configure(
        cfg(
            initial=200,
            minimum=210,
        )
    )

    assert not success

    assert_status(
        model,
        True,
        ErrorCode.INVALID_CONFIG_POWER_RANGE,
        None,
    )


def test_invalid_config_clip_threshold():

    model = PAControllerGoldenModel()

    bad_config = Config(
        initial_power_code=250,
        minimum_power_code=180,
        power_step=5,

        error_threshold_raw=(
            q5_28_from_float(
                0.01
            )
        ),

        clipping_threshold_raw=0,

        max_clip_count=0,
    )

    success = model.configure(
        bad_config
    )

    assert not success

    assert_status(
        model,
        True,
        ErrorCode.INVALID_CONFIG_CLIP_THRESHOLD,
        None,
    )


def test_unknown_command():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg()
    )

    model.unknown_command(
        tx_id=74,
    )

    assert_status(
        model,
        True,
        ErrorCode.UNKNOWN_COMMAND,
        74,
    )


# ============================================================
# Fresh activation after fatal errors
# ============================================================

def test_fresh_activation_after_each_fatal_error():

    error_cases = [

        # PROCESS before CONFIG
        lambda model: model.process(
            80,
            1,
            [
                s(
                    0,
                    0,
                    0,
                    0,
                )
            ],
            tlast_index=0,
        ),

        # zero-length PROCESS
        lambda model: (
            model.configure(
                cfg()
            ),

            model.process(
                81,
                0,
                [],
                tlast_index=None,
            ),
        ),

        # early TLAST
        lambda model: (
            model.configure(
                cfg()
            ),

            model.process(
                82,
                2,
                [
                    s(0, 0, 0, 0),
                    s(0, 0, 0, 0),
                ],
                tlast_index=0,
            ),
        ),

        # missing TLAST
        lambda model: (
            model.configure(
                cfg()
            ),

            model.process(
                83,
                1,
                [
                    s(
                        0,
                        0,
                        0,
                        0,
                    )
                ],
                tlast_index=None,
            ),
        ),
    ]

    for make_error in error_cases:

        model = PAControllerGoldenModel()

        make_error(
            model
        )

        assert model.halted

        # Start a fresh activation.
        model.start_activation()

        assert_status(
            model,
            False,
            ErrorCode.NO_ERROR,
            None,
        )

        assert not model.configured

        # New CONFIG.
        assert model.configure(
            cfg()
        )

        # Valid transaction must now succeed.
        result = model.process(
            99,
            1,
            [
                s(
                    0.25,
                    -0.25,
                    0.25,
                    -0.25,
                )
            ],
            tlast_index=0,
        )

        assert result is not None

        assert (
            result.decision
            ==
            Decision.PASS
        )

        assert (
            result.current_power_code
            ==
            250
        )


# ============================================================
# Maximum supported observation window
# ============================================================

def test_max_window_size():

    model = PAControllerGoldenModel()

    assert model.configure(
        cfg()
    )

    samples = [
        s(
            0,
            0,
            0,
            0,
        )
    ] * MAX_NSAMP

    result = model.process(
        100,
        MAX_NSAMP,
        samples,
        tlast_index=MAX_NSAMP - 1,
    )

    assert result is not None

    assert result.mean_error_raw == 0

    assert (
        result.decision
        ==
        Decision.PASS
    )


# ============================================================
# Run everything
# ============================================================

def main():

    tests = [

        (
            "A perfect constellation",
            test_a_perfect_constellation,
        ),

        (
            "B acceptable error, hand checked",
            test_b_small_acceptable_error_hand_checked,
        ),

        (
            "C excessive error, hand checked",
            test_c_excessive_error_hand_checked,
        ),

        (
            "D clipping counted once per complex sample",
            test_d_clipping_counts_complex_sample_once,
        ),

        (
            "E repeated PA backoff then pass",
            test_e_repeated_power_backoff_then_pass,
        ),

        (
            "F minimum-power saturation",
            test_f_minimum_power_saturation,
        ),

        (
            "G reconfiguration resets state",
            test_g_reconfiguration_resets_power_and_thresholds,
        ),

        (
            "H equality boundaries are acceptable",
            test_h_boundary_equality_is_acceptable,
        ),

        (
            "I negative TX-power code",
            test_i_negative_power_code,
        ),

        (
            "Mean-error rounding ties away from zero",
            test_rounding_mean_error_ties_away_from_zero,
        ),

        (
            "PROCESS before CONFIG",
            test_process_before_config,
        ),

        (
            "Zero-length PROCESS",
            test_zero_length_process,
        ),

        (
            "Early TLAST",
            test_early_tlast,
        ),

        (
            "Missing TLAST",
            test_missing_tlast,
        ),

        (
            "Invalid CONFIG: zero power step",
            test_invalid_config_zero_power_step,
        ),

        (
            "Invalid CONFIG: minimum above initial",
            test_invalid_config_minimum_above_initial,
        ),

        (
            "Invalid CONFIG: clipping threshold",
            test_invalid_config_clip_threshold,
        ),

        (
            "Unknown command",
            test_unknown_command,
        ),

        (
            "Fresh activation after fatal errors",
            test_fresh_activation_after_each_fatal_error,
        ),

        (
            "Maximum supported observation window",
            test_max_window_size,
        ),
    ]

    for name, fn in tests:
        run_test(
            name,
            fn,
        )

    print(
        f"\nAll {len(tests)} "
        f"golden-model tests PASS."
    )


if __name__ == "__main__":
    main()