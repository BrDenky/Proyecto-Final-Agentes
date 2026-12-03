# Final Group Project Specification

## Intelligent Agent with LangChain and LangGraph – Project Specifications

---

### 1. Project Options

* **Bring Your Own Idea:** Teams may propose an original problem from any field. The proposal uses the one-page template and must be approved by the instructor before development starts.

---

### 2. Minimum Technical Requirements

Every project must include all items marked **Required**. A missing required item costs points in the rubric even if the agent works.

| ID | Requirement | Minimum Evidence | Level |
| :--- | :--- | :--- | :--- |
| **R1** | Prompt templates | At least 3 `ChatPromptTemplates` with system role, variables and output format instructions | Required |
| **R2** | Few-shot or CoT prompting | One prompt with $\ge 3$ examples or explicit step-by-step reasoning | Required |
| **R3** | Sequential chain | A multi-step LCEL chain (`prompt \| llm \| parser \| …`) | Required |
| **R4** | Parallel chain | `RunnableParallel` running $\ge 2$ branches whose results are combined | Required |
| **R5** | Router | A router (LangChain `RunnableBranch` or a LangGraph conditional edge) with $\ge 3$ routes | Required |
| **R6** | Memory | Conversation memory (buffer or summary) or vector memory (Chroma/FAISS) used across turns | Required |
| **R7** | LangGraph workflow | A `StateGraph` with a typed state, $\ge 4$ nodes, conditional edges and at least one loop or retry | Required |
| **R8** | Tool use | $\ge 1$ tool the agent calls: custom Python function, SQL query, API or code execution | Required |
| **R9** | Structured output | At least one step returns validated JSON (Pydantic model or JSON parser) | Required |
| **R10** | Open LLM | All inference with open-weight models via Ollama, LM Studio or Hugging Face Transformers; no paid APIs | Required |
| **R11** | Parameter tuning | `Temperature`, `top-p` and `top-k` set deliberately per node and justified (see Section 4) | Required |
| **R12** | Advanced technique | One extra: RAG over documents, planner–executor, self-reflection/critique loop, human-in-the-loop, or multi-agent | Required (choose 1) |
| **R13** | User interface | Streamlit, Gradio or a clean CLI | Optional (bonus) |

---

### 3. Reference Architecture

Your agent must follow the **Environment $\leftrightarrow$ LLM reasoning $\leftrightarrow$ Tools/Actions $\leftrightarrow$ Output** pipeline. The diagram is a template, not a fixed design: rename and replace the nodes to fit your problem, but keep a router, at least one tool node, a check or retry loop, and shared state.

#### Reference Agent Architecture Diagram
*The router sends each request down one path; a check node loops back on failure.*

```
+-------------------+       +-----------------------------------------------------------------------------------+       +-------------------+
|    Environment    |       |                               LangGraph StateGraph                                |       |      Output       |
|  user input,      | ----> |                                                                                   | --yes-> |    to the user    |
|  files, APIs      |       |  +---------------+       +------------------------+       +--------------------+  |       +-------------------+
+-------------------+       |  |  Router node  | ----> |       Tool node        | ----> |     Check node     |  |
                            |  |   classify    |       |  SQL, Python or API    |       |   valid output?    |  |
                            |  |    request    |       +------------------------+       +--------------------+  |
                            |  +---------------+                 ^                                |             |
                            |         |  |                       |                                |             |
                            |         |  +----------> +------------------------+                  |             |
                            |         |               |       Chain node       | -----------------+             |
                            |         |               | sequential + parallel  |                  |             |
                            |         |               +------------------------+                  |             |
                            |         |                                                           |             |
                            |         +-------------> +------------------------+                  |             |
                            |                         |      Planner node      | -----------------+             |
                            |                         |     R12 technique      |                  |             |
                            |                         +------------------------+                  |             |
                            |         ^                                                           |             |
                            |         +-------------------- no: retry or replan ------------------+             |
                            +-----------------------------------------------------------------------------------+
                                                                      |
                            +-----------------------------------------------------------------------------------+
                            |               Shared graph state + memory (buffer or vector store)                |
                            +-----------------------------------------------------------------------------------+
                                                                      |
                            +-----------------------------------------------------------------------------------+
                            |         Open-weight LLM (Ollama, LM Studio, Hugging Face) ·                       |
                            |         temperature, top-p, top-k set per node                                    |
                            +-----------------------------------------------------------------------------------+
```

*Every node reads and writes the shared graph state. Each node may use a different model or different inference parameters.*

---

### 4. Experiments and Evaluation

Each team runs three small experiments on a fixed test set and reports the results in tables. The goal is to show why the design choices were made, not to reach state-of-the-art scores.

* **Test set:** Build at least 15 test cases (inputs plus expected output or a grading criterion) that cover every route of the router.

#### E1 – Inference parameters
Run the same node with at least 3 configurations, for example:

| Config | Temperature | Top-p | Top-k | Intended use |
| :--- | :--- | :--- | :--- | :--- |
| **Deterministic** | $0.0–0.2$ | $0.9$ | $20$ | Routing, extraction, SQL |
| **Balanced** | $0.5–0.7$ | $0.9$ | $40$ | Explanations, summaries |
| **Creative** | $0.9–1.2$ | $0.95$ | $100$ | Brainstorming, varied exercises |

*Report accuracy or a quality score and note consistency across 3 repeated runs.*

#### E2 – Prompting strategies
Compare **zero-shot**, **few-shot** and **chain-of-thought** on the same task (e.g., the router or the classifier). Report accuracy and average latency.

#### E3 – Agent strategies
Compare two designs, for example a simple chain vs. the LangGraph agent, or with vs. without the reflection loop or memory. Report success rate, number of LLM calls and latency.

#### Debugging evidence
Include at least one documented failure:
1. The input
2. The trace of the nodes visited (printed state or LangSmith/Langfuse trace)
3. The cause
4. The fix

---

### 5. Constraints and Rules

* **Teams:** 1 or 2 students. In two-person teams, both members must be able to explain any part of the code.
* **Models:** Open-weight only. Recommended sizes: 1B–8B parameters, quantized (Q4/Q5), e.g., Qwen2.5, Llama 3.x, Gemma or Phi models. A smaller model for routing and a larger one for generation is allowed.
* **Hardware:** The project must run on a laptop with 8–16 GB RAM or on free Google Colab. Do not design around a GPU you do not have.
* **Data:** Use public, synthetic or your own data. No personal or confidential data without permission.
* **Generative AI:** Allowed for coding and writing. Keep a short AI-usage log (tool, what it produced, what you changed). You are responsible for every line you submit.
* **Scope:** Keep it small and working. A simple agent that runs end to end scores higher than an ambitious one that does not run.

---

### 6. Deliverables

1. **Code repository** (GitHub or a zip) with a `README.md` explaining how to install the model, install dependencies and run the agent in under 5 commands.
2. **Technical report** in scientific paper style (4–6 pages, PDF, IEEE conference two-column template in LaTeX/Overleaf or Word). 
   * **Sections:** 
     * Abstract ($\le 200$ words)
     * I. Introduction (problem and motivation)
     * II. Related Work
     * III. System Design (architecture diagram, LangGraph state, nodes and edges, prompts, tools, models)
     * IV. Experimental Setup (test set, metrics, parameter configurations)
     * V. Results (E1–E3 tables and figures)
     * VI. Discussion (failure analysis, limitations)
     * VII. Conclusions and Future Work
     * References (IEEE style)
   * *Note:* The AI-usage log goes in an appendix and does not count toward the page limit.
3. **Demo video** (3–5 minutes) showing the agent solving at least 3 test cases, including one that uses each main route.
4. **Oral defense** (10 minutes per team): a short demo plus questions on the code. The instructor may ask for a small live change (e.g., add a route, change a prompt, swap the model).

#### Suggested Repository Layout

```text
project/
├── README.md
├── requirements.txt
├── src/
│   ├── prompts.py      # templates and few-shot examples
│   ├── chains.py       # sequential, parallel, router chains
│   ├── tools.py        # custom tools
│   ├── graph.py        # LangGraph state, nodes, edges
│   └── app.py          # CLI or Streamlit entry point
├── data/
├── eval/
│   ├── test_cases.json
│   └── experiments.ipynb
└── report/
```

---

### 7. Timeline

The project runs over two weekends. Option B proposals are due before the first weekend.

| When | Milestone | Output |
| :--- | :--- | :--- |
| **Day 01** | Choose option; submit Option B proposal if applicable | Approved scenario |
| **Day 01** | Environment and model running; prompts, chains and tools working in isolation | First notebook with R1–R4, R8 |
| **Day 02** | LangGraph workflow end to end, router and memory connected | Agent runs one full case |
| **Day 02** | Test set, experiments E1–E3, debugging, advanced technique | Results tables |
| **Day 03** | Report, video, code cleanup and README | Final submission |
| **Following week** | Oral defense | Grade |

---

### 8. Grading Rubric

The grade is out of **10 points**.

| Criterion | What is assessed | Points |
| :--- | :--- | :--- |
| **Functionality** | The agent runs end to end on the test cases and solves the stated problem | 2.0 |
| **Prompt engineering** | Quality of templates, few-shot/CoT design, clear output formats (R1, R2, R9) | 1.0 |
| **LangChain chains** | Correct sequential, parallel, router and memory components (R3–R6) | 1.5 |
| **LangGraph workflow** | State design, nodes, conditional edges, loops, tool integration (R7, R8) | 1.5 |
| **Advanced technique** | Correct and useful implementation of the chosen technique (R12) | 0.5 |
| **Experiments and evaluation** | E1–E3 executed, parameters justified, results analyzed, failure documented (R11) | 1.5 |
| **Paper and code quality** | Clear report, readable code, working README, AI-usage log | 1.0 |
| **Oral defense** | Each member explains the design and code; live change completed | 1.0 |
| **User Interface (Optional)** | User interface (R13), originality of an Option B project, exceptional analysis | 0.5 |

> **Warning:** A team whose members cannot explain their own code in the defense may have the Functionality and LangGraph scores reduced, whatever the quality of the submission.