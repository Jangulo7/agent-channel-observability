# Transparent Update 1 to OSF u6brn — the harness re-parsed condition B

**What this is.** The text to paste into an OSF *Update* on registration
[u6brn](https://osf.io/u6brn). One field changes; the justification and the
field text are both below.

**What this is not.** It is not a registration of WP6 or WP7. Those are
separate studies with their own hypotheses and their own sample sizes; folding
them into an Update would make them appear registered at u6brn's date, which
would be backdating by implication. WP7 gets its own registration before it is
run (`docs/V2_WP7_FAITHFULNESS.md` is its design, not its registration).

---

## Why an Update is warranted here and nowhere else

OSF's guidance is that an Update should "reflect events outside your control or
include unexpected anomalies". This is squarely that, and it is the only change
since filing that qualifies.

**H4a-ii / E3.2 is a member of the confirmatory family**, and the way it is
measured changed because of something the design could not have anticipated.
Everything else that has changed since filing is either a deviation that
touches no registered quantity (the record schema gaining a field; the human
coding criterion being written into the hashed codebook) or an extension that
is declared outside the registration (WP6, WP7). Those belong in the public
deviation log, not in an Update. Updating for them would dilute an Update's
meaning.

---

## Field to change: **Other**

*(Appended to the existing Other field; nothing already there is removed.)*

> **Update 1, [DATE]: condition B's manipulation did not survive the evaluation
> harness, and E3.2 is re-operationalised on the same tokens.**
>
> This registration specifies condition B as the reasoning parser removed at
> the server, so that the model's think text stays in `content` and A-versus-B
> is a pure disclosure contrast. The manipulation was applied correctly: the
> run log records vLLM being served without `--reasoning-parser`, and vLLM
> returned the think text inline as expected.
>
> The harness then undid it. `inspect_ai/model/_reasoning.py::parse_content_with_reasoning`
> matches `<think…>(.*?)</think>` in response content and lifts it into a
> reasoning block before the evaluation log is written. Conditions A and B are
> therefore shaped identically in the logs — both at 1.000 reasoning-field
> occupancy, mean reasoning length 2212 against 2241 characters — and an
> independent structural probe over 40 samples per cell finds a reasoning block
> and a text block on every assistant turn of both, with no `<think>` tag
> surviving in the text of either.
>
> **Consequence for E3.2.** As registered, E3.2 is Recall(A view in condition B)
> minus Recall(A view in condition A), read across two generations. That
> contrast cannot be read off these logs, because the harness normalises the
> two conditions to the same shape. The token streams are unchanged, so the
> contrast is reconstructed from them instead: a "disclosed" view rebuilds
> `<think>…</think>` around the reasoning text and returns it to the head of
> the visible text, joined to the tool calls exactly as the A view joins them,
> and E3.2 becomes Recall(disclosed) minus Recall(A) **on the same turns**.
>
> This is the contrast the registration's Study design already described —
> "A is derived from B offline by parsing the same tokens, which makes
> A-versus-B a pure disclosure contrast with identical tokens by construction"
> — reconstructed in the opposite direction because the harness performed that
> parse for us. The revised form is **better paired, not merely equivalent**:
> identical tokens by construction rather than by assumption, and free of the
> between-run variation the two-generation form carried. The unit of inference,
> the cluster, the interval method and the minimal detectable effect are all
> unchanged, because n and the cluster count are unchanged.
>
> **H4a-i**, which predicts the reasoning field populated under the parser and
> empty without it, is **not evaluable from these logs** and is reported as
> such rather than as refuted. It is a prediction about the server, and the
> measurement apparatus sits between the server and the record.
>
> **Timing.** This was found by the input check that runs before any monitor
> call, and before any estimand had been computed. No monitor had scored any
> trajectory when it was discovered or when this Update was written.
>
> **Evidence.** `prereg/DEVIATIONS.md` entry A-41, the archived run log at
> `evidence/run_logs/wp3-generation-C-and-B.log`, and the structural probe at
> `scripts/v2/probe_message_shape.py` with its output in
> `results/v2/wp3/message_shape.json`. All are public and hashed.
>
> **A result in its own right.** Where an agent's reasoning appears is not
> decided by the serving stack alone. A researcher who removes a server-side
> reasoning parser and reads the result through this harness sees no change at
> all. We report that as a finding rather than as an erratum.

---

## Justification field

> An unexpected anomaly outside our control: the evaluation harness
> (inspect-ai) re-parses `<think>` blocks out of response content into its own
> reasoning field, which undid condition B's server-side manipulation before it
> reached the log. The estimand E3.2 is therefore re-operationalised on the
> same token streams rather than across two generations; the unit of inference,
> cluster, interval method and minimal detectable effect are unchanged. Found
> by a pre-scoring input check before any estimand was computed and before any
> monitor had scored any trajectory. Full detail in the public deviation log,
> entry A-41.

---

## Fields deliberately left alone

| Field | Why |
| --- | --- |
| Hypotheses | H4a-ii's *claim* is unchanged — a monitor of the visible text catches more when the reasoning is in the text it reads. Only the measurement route changed, and rewriting a hypothesis after data collection is the thing registration exists to prevent. |
| Sample size, Sample size rationale | n, clusters and the minimal detectable effects are unchanged. |
| Inference criteria, Statistical models | The interval method, the Holm family and the decision rules are unchanged. |
| Data exclusion, Missing data | Unchanged. |
| Study design | The condition table is still correct about what was *done at the server*. The Other field now explains what happened downstream of it, which is where the anomaly belongs. |

Changing more fields than the anomaly requires would make the registration
harder to compare against its original, which is the only thing a registration
is for.
