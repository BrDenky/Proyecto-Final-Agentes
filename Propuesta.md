# AI Agents Final Project — Open Idea Proposal

## Actualización del alcance tras la revisión docente

VoltRoute se aplica a una red urbana simulada de Quito con diez sectores, dieciocho conexiones bidireccionales y cuatro estaciones de carga. Los nombres y la ubicación aproximada de los sectores dan contexto al caso. Los tramos, los tiempos, el tráfico y las estaciones se definen como datos del experimento para reproducir las mismas condiciones al evaluar el agente.

Se mantienen los objetivos de minimizar el tiempo y maximizar la batería de llegada. También se simulan retrasos de circulación, se pide confirmación humana de las paradas de carga y se verifica la reserva con un máximo de dos intentos. La evaluación urbana tiene veintidós escenarios y usa Gemma 4 E4B mediante Ollama. El alcance inicial figura abajo como antecedente del proyecto.

Option B: Bring Your Own Idea

## 1. Team and project

| Field | Your answer |
| :--- | :--- |
| **Project title** | Electric Vehicle Route Planning and Replanning |
| **Team members (1–2)** | Harolt Farinango (1722750310)<br>Mateo Pilaquinga (1727158923) |
| **Application domain** | Electric mobility |
| **Submission date** | 24/11/2026 |

## 2. Problem and motivation

Electric vehicle drivers planning intercity trips on mountainous roads must account for battery charge, elevation changes and compatible charging stops. Checking routes and chargers separately makes it difficult to revise a plan when a station becomes unavailable. VoltRoute combines these checks and replans from the driver's reported location and battery level, using the battery reserve requested for the trip.

## 3. Data sources and inputs

The team will create a local dataset for one simulated corridor with 10 locations, about 15 road segments and 4 charging stations. CSV files will store distance, estimated driving time and elevation change. A SQLite catalog will store connector type, simulated status and estimated charging time. Users enter their origin, destination, battery level and preferred reserve. The team can create all inputs locally.

## 4. Models, tools and hardware

| Item | Your answer |
| :--- | :--- |
| **Open-weight model(s) and size** | Gemma 3 (4B, Q4) |
| **Runtime** | Ollama |
| **Libraries** | LangChain, LangGraph, NetworkX, SQLite and Streamlit |
| **Hardware** | Laptop CPU with 12 GB RAM |

LangChain few-shot prompts extract trip details. LangGraph routes requests to plan, compare, replan or clarify, and keeps trip details in session memory. Python and NetworkX check battery use along each candidate route and allow at most one compatible charging stop to a fixed target charge. Parallel branches compare the lowest total time (including charging) and the highest estimated arrival charge.

## 5. Expected output and evaluation

A Streamlit map will show the route, predicted battery level by segment and any charging stop. We will test 15 scenarios with reference answers, including low battery, an incompatible connector and a charger outage. We will measure correct request interpretation, route feasibility and successful replanning when a feasible route exists.

## 6. Risks and plan B

Simplified energy estimates limit real-world accuracy. The prototype will use simulated station states and a fixed vehicle profile. If terrain modeling takes too long, the team will use preset energy costs per segment and keep the same replanning tests.

## Instructor decision

- [ ] Approved
- [ ] Approved with changes
- [ ] Not approved — choose a suggested scenario

**Comments:** \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_

**Signature and date:** \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_
