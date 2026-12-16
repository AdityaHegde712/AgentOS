# **AI Systems Shortlist Project Plan**

*Role-focused portfolio roadmap for Nitish Kumar*

**Decision:** Build a small number of deep AI-systems projects that demonstrate distributed coordination, performance engineering, failure handling, evaluation, and healthcare safety. The primary positioning will be **AI Systems and Infrastructure Engineer**, with specialized resume versions for Systems, Inference, Agentic AI, Healthcare AI, and Core ML.

# **1\. Current position and target roles**

Your three resume versions already show production backend and security systems, RAG and LLM evaluation, healthcare publications, transformer inference, vLLM serving, and accelerator scheduling. The missing evidence is deeper ownership of distributed AI runtimes, performance experiments, and production-grade reliability.

| Target profile | Position after projects | Current evidence | Gap to close |
| :---- | :---- | :---- | :---- |
| AI Inference / ML Infrastructure | Strongest target | MiniDecode, SLOServe, vLLM, PyTorch, AWS, Kubernetes | Multi-GPU control plane, profiling, routing, measured performance |
| Distributed Systems / ML Platform | Strong target | Java/Spring systems, queues, fault tolerance, TPU simulator | Distributed training runtime and recovery experiments |
| Agentic AI / LLM Evaluation | Strong target | PeopleLens evaluation, hybrid RAG, evidence verification | Public agent runtime and reproducible benchmark suite |
| Healthcare AI / Clinical ML | Good specialized target | Radiology publications, clinical AI, synthetic trials | FHIR/clinical interoperability, safety, auditability |
| Core ML / Model Optimization | Needs evidence | Medical publications, PyTorch, CV and NLP | Training, compression, export, calibration, ablations |

# **2\. Flagship projects to build**

These seven projects are intentionally difficult and connected. Each must produce a public repository, design document, benchmark report, and demo. They are modeled on current industry work in distributed training recovery, elastic training, inference control planes, agent evaluations, and healthcare interoperability.

## **P1. ARCC: Adaptive Recovery and Checkpointing Controller**

**Profile:** Distributed training reliability

**Build:** PyTorch DDP/FSDP, sharded checkpoints, failure detection, straggler diagnosis, recovery planning, rollback, node exclusion, failure injection, and goodput measurement.

**Research contribution:** Compare reactive versus proactive recovery and fixed versus adaptive checkpoint policies.

## **P2. ElasticTrain: Elastic Distributed Training Runtime**

**Profile:** Distributed systems and training infrastructure

**Build:** Worker membership, elastic scheduling, model and optimizer resharding, worker replacement, world-size changes, and communication benchmarks.

**Research contribution:** Measure when continuing with fewer workers is better than restarting and quantify resharding cost.

## **P3. TinyServe-X: From-Scratch LLM Inference Runtime**

**Profile:** AI inference and GPU systems

**Build:** Build on your TinyServe video project: model execution, paged KV cache, continuous batching, prefix caching, Triton kernels, CUDA graphs, tensor parallelism, and an OpenAI-compatible server.

**Research contribution:** Benchmark against Transformers and vLLM using TTFT, inter-token latency, throughput, GPU memory, KV-cache utilization, and multi-GPU scaling.

## **P4. DisaggServe: Prefill-Decode Inference Fabric**

**Profile:** AI inference and GPU systems

**Build:** Separate prefill and decode workers, KV-cache transfer, cache-aware routing, continuous batching, autoscaling, multi-GPU scheduling, and failure recovery.

**Research contribution:** Compare recomputation versus KV transfer using TTFT, inter-token latency, throughput, and GPU utilization.

## **P5. TrainTune: Automatic Distributed Training Optimizer**

**Profile:** Core ML systems and performance engineering

**Build:** Profiler, bottleneck analyzer, configuration search, worker-count and batch recommendations, precision experiments, and reproducible comparisons.

**Research contribution:** Test whether profiler-guided optimization improves throughput without harming convergence.

## **P6. AgentOS: Distributed Agent Execution Runtime**

**Profile:** Agentic AI infrastructure

**Build:** Tool workers, scheduling, durable state, idempotency, retries, timeouts, quotas, authorization, human approval, trajectory logging, and recovery.

**Research contribution:** Compare retry and scheduling policies using completion, cost, latency, and duplicate-side-effect metrics.

## **P7. AgentBench-R: Agent Evaluation and Safety Platform**

**Profile:** Agent evaluation and safety

**Build:** Task environments, deterministic graders, LLM judges, human review, trajectory analysis, safety checks, regression tests, and cost/latency tracking.

**Research contribution:** Measure judge-human agreement, infrastructure noise, hidden failure modes, and early failure prediction.

## **P8. ClinicalTrain: Healthcare ML and Interoperability Platform**

**Profile:** Healthcare AI and clinical ML

**Build:** Synthetic FHIR/OMOP data, de-identification, dataset lineage, distributed training, clinical NLP, access control, audit logs, evidence grounding, and safety escalation.

**Research contribution:** Measure the effect of structured clinical retrieval and safety gates on utility and unsupported claims.

## **P9. ClinicalGuard: Clinical AI Safety and Evaluation Platform**

**Profile:** Healthcare AI safety and evaluation

**Build:** Build a safety layer for ClinicalTrain: evidence verification, medication-interaction tests, uncertainty estimation, escalation rules, clinician review, audit trails, subgroup evaluation, and release gates.

**Research contribution:** Research when a clinical agent should answer, refuse, or escalate, and measure unsupported-claim rate, citation correctness, sensitivity, specificity, and clinician agreement.

# **3\. Projects to feature on each resume**

| Resume version | Project 1 | Project 2 | Project 3 |
| :---- | :---- | :---- | :---- |
| AI Inference / Infrastructure | TinyServe-X | DisaggServe | TrainTune |
| Distributed Systems | ARCC | ElasticTrain | DisaggServe |
| Agentic AI | AgentOS | AgentBench-R | ARCC |
| Healthcare AI | ClinicalTrain | ClinicalGuard | AgentBench-R |
| Core ML | TrainTune | ElasticTrain | ClinicalTrain |

# **4\. Recommended build order**

The order reuses infrastructure from one project in the next. A realistic pace is approximately nine to twelve months part-time, depending on GPU access.

**Phase 0, 1–2 weeks:** Create a shared benchmark and observability layer: experiment configuration, Prometheus metrics, structured logs, Docker Compose, failure-injection helpers, and a standard report format.

**Phase 1, ARCC, 6–8 weeks:** Build a simulator, then integrate a small PyTorch distributed training job. Finish with crash, hang, straggler, corrupt-checkpoint, and network-failure experiments.

**Phase 2, ElasticTrain, 6–8 weeks:** Add worker membership, changing world size, state resharding, worker replacement, and restart-versus-elastic-continuation experiments.

**Phase 3, TinyServe-X, 8–10 weeks:** Use the TinyServe 2.0 project as a learning reference, then implement your own runtime: paged KV cache, continuous batching, Triton kernels, CUDA graphs, and tensor parallelism. Benchmark every optimization.

**Phase 4, DisaggServe, 8–10 weeks:** Use TinyServe-X as the runtime foundation. Add simulated prefill/decode workers, KV-cache transfer, cache-aware scheduling, and latency/throughput benchmarks.

**Phase 5, TrainTune, 5–7 weeks:** Reuse the benchmark layer to profile training and recommend worker count, batch size, precision, and communication settings. Publish ablations.

**Phase 6, AgentOS and AgentBench-R, 8–10 weeks:** Build the runtime first, then evaluate it with a versioned task suite, deterministic graders, human comparison, and failure analysis.

**Phase 7, ClinicalTrain and ClinicalGuard, 10–12 weeks:** Use synthetic data only. Build FHIR resources, clinical retrieval, audit logging, access control, safety escalation, and a release-gate evaluation platform.

# **5\. Definition of shortlist-ready evidence**

* Public GitHub repository with clean installation and reproduction instructions.  
* Design document explaining architecture, invariants, failure modes, and tradeoffs.  
* Baseline comparison, not only a final result.  
* At least one ablation and one failure-injection study.  
* Benchmark table with latency, throughput, cost, recovery, or model-quality metrics.  
* Automated unit, integration, and end-to-end tests.  
* Short demo video showing the system working and recovering from failure.  
* Technical report stating limitations and avoiding unsupported claims.

# **6\. Industry research behind the plan**

* **TinyServe 2.0:** from-scratch LLM inference with Triton kernels, paged attention, CUDA graphs, MoE, tensor parallelism, and asynchronous scheduling. [View source](https://www.youtube.com/watch?v=1demEePpFXU&t=19165s)  
* **Meta:** distributed checkpointing, delta checkpoints, multi-tier storage, fault recovery, and training goodput. [View source](https://engineering.fb.com/2026/10/19/data-center-engineering/inside-prometheus-gigawatt-scale-supercluster/)  
* **PyTorch:** sharded distributed checkpointing, asynchronous saving, and loading across changed topologies. [View source](https://docs.pytorch.org/docs/main/distributed/checkpoint.html)  
* **Google:** profiler-driven, multi-agent performance optimization for distributed training and serving. [View source](https://research.google/pubs/prompts-performance-optimization-via-multi-agent-planning-for-llm-training-and-serving/)  
* **vLLM and llm-d:** distributed inference fleets, prefix-aware routing, SLO-aware autoscaling, and prefill/decode disaggregation. [View source](https://docs.vllm.ai/en/stable/deployment/integrations/llm-d/)  
* **Anthropic and OpenAI:** realistic agent evaluations, long-horizon tool use, trajectory monitoring, and production/evaluation gap analysis. [View source](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)  
* **Hippocratic AI:** FHIR/HL7 integration and healthcare AI platform connectivity. [View source](https://jobs.a16z.com/jobs/hippocratic-ai/3e6791b0-8dec-46f8-9541-8967f617da4f--integration-engineer)

# **7\. Expected shortlist outcomes**

No project can guarantee a shortlist. This plan is designed to make your applications credible for:

* ML Infrastructure Engineer and Training Infrastructure Engineer  
* AI Inference Engineer and LLM Serving Engineer  
* Distributed Systems Engineer and ML Platform Engineer  
* Agent Engineer, LLM Evaluation Engineer, and AI Safety Engineer  
* Healthcare AI Engineer and Clinical ML Engineer  
* Core ML Engineer roles involving model optimization and deployment

Your highest-probability initial targets are AI Inference/Infrastructure and Distributed Systems/ML Platform because they align most directly with your MiniDecode, SLOServe, TPU scheduling, backend production, and PeopleLens experience. Agentic AI and Healthcare AI should be specialized resume tracks. Core ML should be pursued after TrainTune and ClinicalTrain provide stronger training and experiment evidence.

# **8\. Final decision**

Start with ARCC, then build ElasticTrain and TinyServe-X. Use TinyServe-X as the implementation foundation for DisaggServe. Add TrainTune for research depth, AgentOS plus AgentBench-R for the agentic profile, and ClinicalTrain plus ClinicalGuard for the healthcare profile. Keep one consistent education date and tailor each resume to the role instead of submitting one general resume everywhere.