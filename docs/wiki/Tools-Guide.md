# Testing Tools Guide

Every tool exposes `run(device, parsers, target, budget, out_dir, extensions) -> RunResult` conforming to `testing_core.Tool`.

---

## 1. APE (`harmony-ape`)

Dynamic GUI model abstraction and SATA exploration.

- **Entry point:** `ape.run(device, parsers, target, budget, out_dir, extensions)`
- **Extensions (`ape.ApeExtensions`):**
  - `collect_new_crashes(target: Target, out_dir: Path) -> tuple[CrashReport, ...]` (required on extensions object if passed; pass `None` to skip)
  - Optional attributes: `widget_rules: tuple[WidgetRule, ...]` (built via `ape.compile_widget_rules(...)`) and `episode_seed: int` (enables `ReleaseEpisodes` stability/periodic restarts)

```python
import ape
from testing_core import Budget, Target

rules = ape.compile_widget_rules([
    {"match": {"type": "TextInput"}, "actions": ["CLICK"], "text": "hello@example.com"}
])

class MyApeExtensions:
    widget_rules = rules
    episode_seed = 42

    def collect_new_crashes(self, target, out_dir):
        return ()

res = ape.run(device, parsers, Target("com.example.demo", "EntryAbility", "entry"),
              Budget(duration_s=300, max_steps=200), out_dir, MyApeExtensions())
```

---

## 2. Odin (`odin-hos`)

GUI trace replay and bloat/performance differential analysis.

- **Entry point:** `odin_hos.run(device, parsers, target, budget, out_dir, extensions)`
- **Extensions (`odin_hos.OdinExtensions`):**
  - `traces: tuple[Trace, ...]` — recorded GUI traces to replay
  - `counters: CounterObserver | None = None` — optional performance counter observer for baseline cost comparison
- **Artifacts:** writes `traces.jsonl` and `report.json` to `out_dir`.

```python
import odin_hos
from odin_hos.traces import TraceStore
from testing_core import Budget, Target

traces = tuple(TraceStore(Path("recorded_traces.jsonl")).load())
res = odin_hos.run(
    device,
    parsers,
    Target("com.example.demo", "EntryAbility", "entry"),
    Budget(duration_s=300, max_steps=100),
    out_dir,
    odin_hos.OdinExtensions(traces=traces, counters=None),
)
```

---

## 3. AHATest (`ahatest-harmony`)

Want-aware GUI and component testing combining APE GUI exploration with HarmonyOS Want/CommonEvent mutation.

- **Entry point:** `ahatest.run(device, parsers, target, budget, out_dir, extensions)`
- **Extensions (`ahatest.AhatestExtensions`):**
  - `hap_path: Path | None = None` — optional HAP or `module.json` (a minimal manifest is synthesized from `Target` if omitted)
  - `mode: TestMode = TestMode.HOST_MIXED` — `HOST_MIXED`, `GUI_ONLY`, `WANT_ONLY`, or traced modes (`AHA_TEST`, `AHA_KV`, `AHA_CV`)
  - `seed: int = 42`, `clean_app: bool = False`, `crash_spec: HarmonyCrashSpec | None = None`
  - `observation_stream: str | None = None` + `tracer_backend: ahatest.TracerBackend | None = None` — required for `AHA_TEST`/`AHA_KV`/`AHA_CV`
  - `want_sender: ahatest.NativeWantSender | None = None` — optional extension for native service/extension Want delivery
- **Artifacts:** writes `result.json` to `out_dir`.

```python
import ahatest
from ahatest.config import TestMode
from testing_core import Budget, Target

res = ahatest.run(
    device,
    parsers,
    Target("com.example.demo", "EntryAbility", "entry"),
    Budget(duration_s=600, max_steps=120),
    out_dir,
    ahatest.AhatestExtensions(hap_path=Path("app-entry.hap"), mode=TestMode.HOST_MIXED, seed=42),
)
```

---

## 4. Fastbot2 (`fastbot2-harmony`)

Model-based GUI testing with reinforcement learning and probabilistic reuse models.

- **Entry point:** `fastbot2_harmony.run(device, parsers, target, budget, out_dir, extensions)`
- **Extensions (`fastbot2_harmony.Fastbot2Extensions`):**
  - `hap_path: Path | None = None`, `install_hap: bool = False`, `clean_before_run: bool = False`
  - `seed: int = 42`, `throttle_ms: int = 0`, `stop_on_crash: bool = False`, `config_dir: Path | None = None`
  - `shell_extension: fastbot2_harmony.ShellExtension | None = None` — optional extension for `SHELL_EVENT` steps
- **Artifacts:** writes `result.json` and `model.fbm` to `out_dir`.

```python
import fastbot2_harmony
from testing_core import Budget, Target

res = fastbot2_harmony.run(
    device,
    parsers,
    Target("com.example.demo", "EntryAbility", "entry"),
    Budget(duration_s=600, max_steps=300),
    out_dir,
    fastbot2_harmony.Fastbot2Extensions(seed=42, throttle_ms=250),
)
```

---

## 5. Sapienz (`sapienz-harmony`)

Multi-objective search-based GUI testing (NSGA-II) optimizing coverage, crash discovery, and test sequence length.

- **Entry point:** `sapienz_harmony.run(device, parsers, target, budget, out_dir, extensions)`
- **Extensions (`sapienz_harmony.SapienzExtensions`):**
  - `hap_path: Path | None = None` (synthesizes a minimal HAP if omitted)
  - `seed: int = 42`, `population_size: int = 2`, `test_cases_per_individual: int = 1`, `max_generations: int = 1`
  - `evdev: sapienz_harmony.EvdevInjector | None = None` — optional extension for hardware input (`evemu-event` / display rotation / fold)
- **Artifacts:** writes `result.json` to `out_dir`.

```python
import sapienz_harmony
from testing_core import Budget, Target

res = sapienz_harmony.run(
    device,
    parsers,
    Target("com.example.demo", "EntryAbility", "entry"),
    Budget(duration_s=900, max_steps=10),
    out_dir,
    sapienz_harmony.SapienzExtensions(hap_path=Path("app-entry.hap"), population_size=10, max_generations=5),
)
```

---

## 6. HarmonyMole (`harmonymole`)

Attribute-sensitive reachability analysis and directed GUI replay.

- **Entry point:** `harmonymole.run(device, parsers, target, budget, out_dir, extensions)`
- **Extensions (`harmonymole.MoleExtensions`):**
  - `crash: CrashSpec | None = None` — optional target crash specification
  - `mode: AnalysisMode = AnalysisMode.EVENT`
  - `seed: int = 42`, `throttle_ms: int = 0`, `text_dictionary: tuple[str, ...] = ()`
- **Artifacts:** writes `result.json` to `out_dir`.

```python
import harmonymole
from testing_core import Budget, Target

res = harmonymole.run(
    device,
    parsers,
    Target("com.example.demo", "EntryAbility", "entry"),
    Budget(duration_s=300, max_steps=80),
    out_dir,
    harmonymole.MoleExtensions(seed=42, throttle_ms=300, text_dictionary=("demo", "test")),
)
```
