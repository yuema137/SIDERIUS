<p align="center">
  <a href="https://siderius.scitra.org">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="src/tools/candidate_console/static/siderius-logo-dark.svg">
      <img alt="SIDERIUS" src="src/tools/candidate_console/static/siderius-logo-light.svg" width="420">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://siderius.scitra.org"><b>Website</b></a> ·
  <a href="https://siderius.scitra.org/getting-started">Getting started</a> ·
  <a href="https://siderius.scitra.org/tutorials">Tutorials</a> ·
  <a href="https://siderius.scitra.org/docs">Documentation</a> ·
  <a href="https://siderius.scitra.org/case-studies">Case studies</a> ·
  <a href="https://arxiv.org/abs/2610.14024">Paper</a>
</p>

# SIDERIUS

**S**cientific **I**nquiry, **D**esign, **E**xploration, and **R**easoning
**I**ntegrated **U**sing multi-agent **S**ystems

**Develop supervised ML models through a recorded cycle of research and experiments.**

Suppose you have a dataset and want to find a useful model. You need to decide
what to try, implement it, train it, check the result and decide what to change.
SIDERIUS provides research agents and execution tools for this cycle. It saves
model code, measurements and iteration records so the next experiment can use
what the previous one found.

Working with the framework involves two parts:

- **Declare the task:** tell SIDERIUS what your data means, what a model must
  predict and how you will judge its results.
- **Use research capabilities:** ask it to review literature, propose a model,
  implement it, check its code, train and tune it, or interpret the results.

You also choose **the policy for using those capabilities**: which step to call
next, what evidence to pass along, how much compute to spend and when to stop.
A saved workflow can specify this in advance. Your coding agent can also choose
the next call as the research develops. The scientific task remains explicit
in either case.

## Declare the scientific task

Start with a small example: classify a row of four numbers into one of two
classes. The shipped [synthetic Quickstart](examples/quickstart/README.md)
contains a complete task package for this problem.

| Scientific question | This example's declaration |
| --- | --- |
| What does a model read? | A batch of four-feature vectors, shaped `[B, 4]` |
| What must it return? | Two class logits per row, shaped `[B, 2]` |
| How does training measure error? | Cross entropy |
| How do we compare predictions? | Accuracy on the declared evaluation rows; higher is better |
| Which data may training use? | Two declared training shards; a separate shard supplies evaluation rows |
| What other checks establish scientific validity? | This demonstration explicitly declares no task Health checks |

A **task package** puts these decisions into declarations and Python plugins.
The declarations describe the model interface, objective, metric and checks;
the plugins implement task-specific work such as reading rows and computing
the metric. A manifest selects these pieces. For this example it is
[`quickstart.yaml`](configs/task_composition/quickstart.yaml).

For instance, this excerpt from that manifest selects the training objective:

```yaml
objective:
  config:
    loss_type: ce
    reduction: mean
```

The [complete manifest](configs/task_composition/quickstart.yaml) also names
the data reader, accuracy implementation, model plugin and other declarations.
The excerpt alone is not a task package. To use your own data, you supply these
scientific meanings in your own project; you do not add dataset-specific rules
to the framework. The [CSV classification template](examples/task_templates/csv_classification/README.md)
is a starting point for real tabular data.

For a scientific task, a good score may be insufficient. You might also need
checks for forbidden information use or physically implausible predictions.
SIDERIUS calls these **Health checks**: your task supplies the applicable
checks and thresholds, and the run's Health policy determines whether failures
invalidate a result or are recorded as evidence. The tiny Quickstart teaches
the mechanics without claiming scientific validity.

See [what a task package contains](docs/concepts/task-package.md) for the
pieces to supply and [define a task](docs/guides/define-a-task.md) for their
interfaces.

## Use research capabilities

Once the task is defined, you can organize the research work around it.
Each **capability** performs a particular job with a structured request and
result. It can use an LLM and its own tools internally; the caller supplies
its required task context, evidence, settings and result storage.

| Capability | What you give it | What it produces |
| --- | --- | --- |
| Interpret results | Task context and available experiment history | An interpretation that can guide the next proposal |
| Review literature | A research question and search guidance | Literature findings and supporting references |
| Propose a model | Task context, advice and available findings | A model proposal and implementation specification |
| Implement a model | A model specification and task interface | Model code and implementation information |
| Validate code | Generated implementation and validation context | A pass/fail result with findings before training |
| Train & tune | A validated candidate, task and training settings | Training/tuning records, evaluation results and model artifacts |

These jobs exchange typed inputs and outputs. A workflow connects them through
named mappings that construct the next request from earlier results. The
framework checks those connections; the available execution routes support
specific combinations. The [workflow examples](examples/workflow_declarations/README.md)
show complete, supported arrangements to copy.

Follow the four-feature classifier through one such arrangement:

```text
Task + advice to start with a small baseline
  → Propose: describe a classifier that reads four features and returns two logits
  → Implement: write the model code
  → Validate: check the implementation before training
  → Train & tune: fit the candidate and evaluate its predictions
  → Result: inspect the score, checks and recorded evidence
```

The native trainer owns optimization, validation and checkpoint handling;
task plugins supply their declared model computation and scientific semantics.
The execution core controls data access, execution, scoring and validity checks.
An agent's explanation of a result does not replace those measurements.

There is also an optional **Data Analysis** capability for running analysis
code on task data under an explicit access policy. It needs separate task
configuration and is not an extra step that can simply be inserted into every
workflow. See [Data Analysis](src/nodes/data_analysis_agent/data_analysis_agent.md).

<a id="choose-the-execution-workflow-or-orchestration"></a>

## Choose the execution: workflow or orchestration

The capabilities say **what work can be done**. The research policy says **how
to organize that work**. For our classifier, you could run the four steps once,
or interpret each result and try another model until a limit is reached.

| Execution | Who chooses the next capability call? | What you write |
| --- | --- | --- |
| **Workflow** | You specify the steps, connections and supported loop/stop rules in advance | A saved `workflow.py` declaration |
| **Orchestration** | Your coding agent chooses calls from the evidence available during the run | A caller script and explicit run constraints in your project |

For a workflow, start with
[`reusable_training.py`](examples/workflow_declarations/reusable_training.py):
it declares Propose → Implement → Validate → Train & tune once.
[`research_loop_request_input.py`](examples/workflow_declarations/research_loop_request_input.py)
adds interpretation and repeats the research body at most three times. If a
completed iteration does not improve and another iteration remains, it pauses
for your input. You can inspect the steps, advice, training budgets and stop
conditions before preparation.

With orchestration, your agent might decide it needs a literature review before
another proposal, or more analysis after an unexpected result. The
[orchestration setup guide](src/tools/orchestration_setup/README.md) installs
the capability instructions in your external project; you and your agent then
write the caller and configure its permitted data access and resources.
Installing those instructions does not create or launch a research run.

Both routes use existing capability implementations and task interfaces.
Choosing an outer research policy does not remove the task's data-access rules,
training constraints or validity checks. Capabilities can still contain their
own reasoning, retries and tuning. You express these choices through the
supported workflow settings or caller code.

A workflow is a useful first choice when you know the cycle you want to run.
Orchestration gives the caller more room to adapt the research process, with
more setup and potentially more LLM cost. The model used by your coding agent
is separate from the models serving the research capabilities.

<a id="start-with-your-coding-agent"></a>

## Quick start with your coding agent

You need Python 3.12+ and uv. Keep your dataset and your research project
outside this source checkout. Install the selected checkout with:

```bash
git clone https://github.com/yuema137/SIDERIUS.git
cd SIDERIUS
uv sync --group dev --frozen
```

Use this checkout's own `.venv/bin/python` for subsequent commands.
Real runs that train models also need:

- **An NVIDIA GPU with CUDA.** There is no CPU training mode; a training run
  without a GPU is refused before any model call. Offline setup and synthetic
  component checks can run on CPU.
- **Provider API keys** for real model calls. Offline checks need none. Follow
  [API keys](docs/getting-started/installation.md#api-keys) for the selected
  entry point; the CLI and browser console read credentials differently.
- **Linux and working bubblewrap** for preparing and running workflows.
  Run the [bubblewrap check](src/tools/workspace_sandbox/README.md#check-that-bubblewrap-works)
  on the execution machine.

### Inspect a small workflow offline

From the installed checkout, inspect the complete one-pass example:

```bash
.venv/bin/python -m workflows.definition to-json \
  --input examples/workflow_declarations/reusable_training.py
```

It prints structured workflow JSON to standard output. Look for the four
nodes with `capability` values `proposal`, `implementation`, `validation` and
`tuning`, then the `training_settings` and `preparation_options` sections.
These show the work to perform, its budgets and your guidance.

This command reads and checks the declaration's structure. It does not prepare
the task, call a provider or train a model. The [Quickstart notebook](examples/quickstart/quickstart.ipynb)
([HTML](examples/quickstart/quickstart.html)) continues through synthetic data
preparation, task inspection and an offline preparation check, then shows the
commands for a real launch.

### Start on your own data

Open the checkout in your coding agent, such as Codex or Claude Code. For a
classification task like the example, paste this request and replace the paths:

```text
Use SIDERIUS to develop a classifier from my CSV data in /data/my-classifier.
Keep the task package and experiments in ~/classifier-research, outside the
framework checkout. Help me define the feature/label columns, data splits,
model input/output, training objective, validation metric and validity checks.
Keep the test split out of search feedback.

Start with a small baseline and a one-pass workflow: Propose → Implement →
Validate → Train & tune. Show me the task package, workflow.py, LLM profile,
training budgets, preparation request, launch command and result paths before
preparing or launching the run. Ask about scientific choices I have not supplied.
```

Your agent follows the repository's
[setup guidance](docs/agent-reference/siderius-setup-review/SKILL.md), inspects
your data and hardware, and helps write the task and experiment files in your
project. No global skill installation is needed. You review:

| File | What you are deciding |
| --- | --- |
| `task.yaml` and its declarations/plugins | Data meaning, model interface, objectives, metrics and task checks |
| `workflow.py` | Capability calls, connections, advice, loop rules and training settings |
| `llm.json` | Provider and model for each research role |
| `reusable-request.json` | Task/workflow bindings, result location, resource/access settings and provider key names |

[Getting started](docs/getting-started/README.md#write-and-run-a-workflow-declaration)
gives the ordered commands to prepare, launch, monitor and read the run.
Preparation captures what will run offline; submission launches the prepared
run. Real execution consumes GPU resources and incurs API charges.

<a id="choose-how-you-work-with-your-agent-professional-or-assistant"></a>
<a id="professional-bring-your-plan"></a>
<a id="assistant-describe-your-problem"></a>

You can bring a detailed research plan (**Professional**) or ask the agent to
guide the choices (**Assistant**). These describe how you collaborate, not
software modes. Both can use a workflow or orchestration, and you can author
the files by hand. An optional [setup review](src/tools/setup_review/README.md)
can help inspect supported configurations.

<a id="choose-models-by-role"></a>

### Choose models by role

Every workflow preparation request must name an LLM profile in
`llm_config_file`. For a small flow check, copy
[`default.json`](configs/llm/default.json) into your project as `llm.json`.
It uses GPT-5.6 Luna for every role, `medium` reasoning and one transport
attempt per call. For research runs, the recommended
[`openai-moderate-v1.json`](configs/llm/openai-moderate-v1.json) uses
`gpt-6-astra` for the three proposer stages and validator, and `gpt-5.6-luna`
for the other workflow roles, with `medium` reasoning.

You can choose a supported provider/model independently by role without
changing the workflow. Model selection does not impose a spending limit or
guarantee a better result. See the [profile guide](configs/llm/README.md) and
[supported providers and tested configurations](docs/reference/model-qualification.md).
Paper replay uses its [recorded experiment configurations](https://github.com/yuema137/siderius-exp).

### How to tell a run worked

A completed run may still have no valid model. First check that its predictions
are **scoreable**: the declared metric can be computed. Then inspect Health:
a **Blocking** failure invalidates a candidate; a **Recording** check stores
evidence without invalidating it. Code validation before training and task
Health after execution answer different questions.

For scientific comparisons, use the best valid **Formal** score: the result
must be scoreable, pass every applicable Blocking Health check and belong to a
run declared **Scientific**. Diagnostic demonstrations do not establish this
standing. [Read the result](docs/getting-started/README.md#6-read-the-result)
shows where to find the score, Health verdict and run standing.

<a id="quickstart"></a>

## Check your installation

These two synthetic component checks need no credentials, GPU work or external
data. Run them from the installed checkout:

```bash
.venv/bin/python -m pytest \
  tests/unit/examples/test_quickstart_pack.py::test_composition_authority_resolves_from_this_checkout \
  tests/unit/examples/test_quickstart_pack.py::test_shipped_manifest_composes_with_the_declared_values -q
```

Expected: `2 passed` and exit status 0. They check that the task composes from
this checkout with its declared values. They do not qualify provider access,
CUDA, training or scientific model quality. See the
[synthetic Quickstart](examples/quickstart/README.md) for the example's scope
and its existing evidence.

## Try the browser console (experimental)

The SIDERIUS 1.1 browser console can show, edit and run a saved workflow, but
its screens and settings may change. Use the coding-agent route for research
runs and inspect the saved `workflow.py` to see exactly what runs.

The [console first-hour path](docs/getting-started/README.md#your-first-hour-from-the-example-to-your-own-task)
walks through installing an example bundle, registering a task, starting the
console and following **Task → Workflow → Run → Monitor**. It also explains
how to register your own task. The console requires Linux, an NVIDIA GPU and
bubblewrap.

## Try an existing task with siderius-exp

This repository provides the framework. The companion
[`siderius-exp`](https://github.com/yuema137/siderius-exp) provides scientific
task packages, experiments, launch scripts and tutorials.

Start with its [tutorial guide](https://github.com/yuema137/siderius-exp/blob/main/tutorials/README.md):
TESS (stellar rotation), TIDMAD (waveform denoising), Project8 (electron energy)
and LIGO (chirp mass). Each quick demo runs three research iterations; these
are workflow demos, not reproductions of the paper's artifacts or scores.
Follow its [setup guide](https://github.com/yuema137/siderius-exp/blob/main/tutorials/paper/README.md)
for compatible revisions, data, GPU requirements and credentials. Tasks,
configurations and results stay in your external project.

<a id="paper"></a>

## Paper and architecture

Read [Beyond a Better Score: Long-Horizon Agentic ML Development and Evaluation Protocol for Physics Time Series](https://arxiv.org/abs/2610.14024).
It studies model development on TIDMAD, TESS, Project8 and LIGO, including
scientific validity and exploration under compute budgets.

### How the pieces fit together

[![Infrastructure and typed capability contracts](docs/assets/paper/figure1.svg)](docs/assets/paper/figure1.svg)

**Figure 1.** A scientist, workflow or LLM orchestrator can call research
capabilities through typed contracts. The caller assembles inputs and controls
the research process; each capability owns its reasoning and tools.

[![Task specification and multilayer evaluation](docs/assets/paper/figure2.svg)](docs/assets/paper/figure2.svg)

**Figure 2.** The task package separates training objectives, validation
monitoring, scientific ranking and supporting evidence. Offline behavioral
review adds evidence for scientific acceptance without feeding its judgments
back into search.

[![Valid and non-valid TIDMAD models versus estimated LLM cost](docs/assets/paper/figure3.svg)](docs/assets/paper/figure3.svg)

**Figure 3.** In the paper's TIDMAD comparison, fixed workflows had the lowest
estimated LLM cost. Orchestration without Data Analysis produced the most valid
models and the best valid score. This is evidence under those experimental
conditions, not a guarantee for other tasks. Cost estimates exclude GPU training.
The [figure sources](docs/assets/paper/README.md) record export details.

![Physics time-series validation R² against S4D references](docs/assets/results/physics.svg)

![Cancer gene identification: best Formal test AUPRC with adaptive test feedback, against TREE references](docs/assets/results/cancer.svg)

These result plots have different evaluation conditions. See
[comparison data and conditions](docs/assets/results/provenance.md), the
[SIDERIUS paper](https://arxiv.org/abs/2610.14024) and the
[TREE paper](https://doi.org/10.1038/s41551-024-01312-5) before interpreting them.

<a id="what-an-experiment-is-made-of"></a>

## What you choose

Your task defines the scientific question; the workflow or caller defines the
experiment conducted on it. More search time changes the experiment. Changing
the metric changes how results are judged. Keep both choices explicit.

The run workspace stores its bindings, generated models and results.
Preparation creates one workspace per run; `store.json` configures where
prepared runs may live and where launch records are kept. Resume checks the
recorded inputs and refuses incompatible changes. Start a fresh workspace for
changes to pinned settings; see [workspaces and resume](docs/guides/workspaces-and-resume.md).

## Find the right part

| Need | Start here |
| --- | --- |
| Learn, configure or operate SIDERIUS | [Documentation](docs/README.md) |
| Try framework contracts on synthetic data | [Examples](examples/README.md) |
| Find a research capability or execution owner | [Source map](src/README.md) |
| Choose policy or provider routing | [Configuration](configs/README.md) |
| Prepare, launch and follow a run | [Getting started](docs/getting-started/README.md#write-and-run-a-workflow-declaration) |
| Find the older chain launcher, Slurm and diagnostic scripts | [Scripts](scripts/README.md) |
| Contribute a change | [Contribution reference](CONTRIBUTING.md), [tests](tests/README.md) |

Repository standards are owned by [CLAUDE.md](CLAUDE.md). Scientific packages,
campaigns and historical paper evidence belong to
[siderius-exp](https://github.com/yuema137/siderius-exp), which pins its compatible
framework revision independently of this repository's latest development head.

## License

Original SIDERIUS software and documentation are available under the
[MIT License](LICENSE). Third-party portions retain their own terms and
attribution; see [NOTICE](NOTICE). External datasets and dependencies have
separate licenses. This repository's license does not replace them.
