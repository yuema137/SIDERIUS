# Prediction feedback integration fixture contract

`test_prediction_feedback.py` owns exactly the two feedback witnesses moved from
`nodes/test_result_interpretation_agent.py::test_interpretation_feedback_loop`
(refuted and confirmed parameters) and
`protocols/test_interp_to_propose.py::test_interp_to_propose_feedback_loop`.
Their outcome, actual-value, discovery, runtime vocabulary, persistence and
proposer prompt assertions remain. The original modules retain `real_run`;
their other tests, including the score-table prompt witness, are still skipped
without an explicit real-provider flag. No CI integration selection is added.

Only the moved tests carry `dual_mode`. Their default mode uses the existing
recording bridge. Real mode still requires an explicit `--real-llm` (or legacy
`--real-api-call`) flag, then the existing credential check. Ambient credentials
alone do not enable it. Offline validation clears `PYTEST_ADDOPTS`, overrides
`addopts` to empty and supplies neither real flag. Real-provider execution needs
separate budget authorization; it is not part of this fixture repair.

Each input explicitly supplies `shipped_spec()` as its fixture metric. The
proposal prompt witness requests `synthetic_dataset_profile`; there is no ambient
dataset default. Each previous proposal is deep-copied before stamping the public
`ObservedPredictionReference`. Its value comes from the existing synthetic
`_SEED_WAVENET` summary's recorded best score, 5.576, representing the valid
proposal-time observation in this scenario. It is supplied fixture evidence,
not a scientific measurement or an observation extracted from the authored
prediction's `current_value`. The public stamp binds metric id and direction
and uses the schema's `interpretation_best_valid` source. This schema has no
artifact/run/scope fields; this repair does not invent such provenance.

The production owner remains
`nodes.result_interpretation_agent.prediction.read_observed_prediction_reference`.
A missing stamp leaves the prediction unevaluated; a mismatching metric stamp
is refused. The tests must not monkeypatch that policy, derive a measured
baseline from authored text, or mutate the imported legacy proposals. Changed
fixture presentation/selection does not alter production prompts, scientific
configuration, archive bytes or execution/source identities.
