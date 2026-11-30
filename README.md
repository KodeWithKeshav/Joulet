# ⚡ Joulet Digital Twin Platform

**Decentralized Energy Trading with Real-time Physics Simulation**

Joulet is a cutting-edge energy trading platform that bridges the gap between physical power grids and blockchain-based markets. It features a "Digital Twin" architecture where a real **Modelica** physics simulation drives the entire ecosystem, allowing for realistic testing of energy generation, grid instability (brownouts), and automated smart contract responses.

**Note:** This is an MVP demonstrating the cryptographic protocol and oracle architecture. Production deployment would require distributed infrastructure and hardware-level security (TEEs).

---

## 🏗 System Architecture

The system is composed of four integrated layers:

```mermaid
graph TD
    A[Physics Layer] -->|Modelica 230V AC| B[IoT Bridge]
    B -->|RMS Voltage & Power| C[API Layer]
    C -->|Transactions| D[Blockchain]
    C -->|Live Websocket/Poll| E[Frontend]
    D -->|Events| E
```

### 1. Physics Layer (Modelica)
- **File**: `iot-simulation/GridSystem.mo`
- **Engine**: OpenModelica
- **Simulation**: A realistic 230V AC Grid model (50Hz) with:
    - **Variable Load Profile**: Simulates changing household consumption.
    - **Noise Injection**: random voltage fluctuations.
    - **Brownout Injection**: Artificial instability events (Voltage < 210V).

### 2. IoT Bridge (Python)
- **File**: `iot-simulation/grid_bridge.py`
- **Tech**: OMPython
- **Role**: Connects the Modelica simulation to the digital world. It calculates **RMS Voltage** in real-time from the raw AC sine wave and pushes telemetry to the API.

### 3. API Layer (Flask)
- **File**: `iot-simulation/api_bridge.py`
- **Port**: 5001
- **Intelligence**: Monitors grid health.
    - **Normal Operation**: Aggregates energy production data.
    - **Emergency Mode**: If Voltage drops below **210V**, it triggers a **High-Priority Transaction** to the blockchain to secure pending energy credits before a potential blackout.

### 4. Blockchain Layer (Ethereum)
- **Contract**: `JouletToken (JLT)`
- **Role**: Decentralized ledger for energy verification ("Proof of Generation").

### 5. Visualization Layer (React)
- **Dashboard**: `client/`
- **Port**: 5173
- **Features**: Live "Grid Monitor" with real-time voltage gauge and incident logs.

---

## 🌟 Key Features

### ✅ Real-time Brownout Detection
The system monitors the grid 10 times per second. If the RMS voltage dips below the safety threshold (210V), the system identifies a "Brownout" event.

### ✅ Automated Blockchain Response
Upon detecting instability, the IoT layer automatically "flushes" any accumulated energy credits to the blockchain. This ensures that energy producers are credited for their generation even if the grid goes down moments later.

### ✅ Visual "Digital Twin" Dashboard
The frontend provides a dedicated **Grid Monitor** view that mirrors the state of the physics simulation, showing:
- Live Voltage Gauge (Green/Red)
- Real-time Sine Wave visualization
- Historical Log of grid anomalies

---

## ⚙️ Configuration Note

**Token Conversion Rate:**
- **Hackathon/Demo Configuration:** 10 kWh = 1 JLT (for fast demonstrations and real-time token visualization)
- **Production Recommendation:** 1000 kWh = 1 JLT (per economic model in proposal)
- **Adjustable:** The `currentDifficulty` parameter in `blockchain/contracts/JouletToken.sol` (line 24) is dynamically adjustable

The demo uses an accelerated minting rate (100x faster) to showcase token generation during hackathon presentations. For production deployment, this would be changed to 1000 before deploying the contract.

---

## 🚀 Getting Started

### Prerequisites
1.  **Node.js** & **Python 3.10+**
2.  **OpenModelica** (Required for the physics simulation)
    -   *Mac*: there is no working Homebrew formula (it is disabled upstream). Install via conda-forge instead: see [Paper Experiments: PV Inverter Model](#-paper-experiments-pv-inverter-model-openmodelica) below.
    -   *Windows*: Download installer from openmodelica.org

### Installation
```bash
# 1. Install dependencies
cd joulet-project
chmod +x start.sh

# 2. Start the full stack (Blockchain, API, Grid Sim, Frontend)
./start.sh
# Select Option 1 ("Start Full Stack")
```

### Manual Startup (for debugging)
If you prefer running components in separate terminals:

**Terminal 1: Blockchain**
```bash
cd blockchain
npx hardhat node
# (In new tab) Deploy contract:
npx hardhat run scripts/deploy.js --network localhost
```

**Terminal 2: API Bridge**
```bash
cd iot-simulation
source venv/bin/activate
pip install -r requirements.txt
python api_bridge.py
```

**Terminal 3: Grid Simulation**
```bash
cd iot-simulation
source venv/bin/activate
python grid_bridge.py
```

**Terminal 4: Frontend**
```bash
cd client
npm run dev
```

---

## 🔧 Configuration

**`iot-simulation/.env`**
```ini
RPC_URL=http://127.0.0.1:8545
API_PORT=5001
diff_window_sec=60
```

**`client/.env`**
```ini
VITE_API_URL=http://localhost:5001
```

---

## 🧪 Testing the Simulation

1.  Open the Dashboard at **http://localhost:5173**.
2.  Navigate to **Grid Monitor** sidebar item.
3.  Watch the voltage gauge. It should hover around **230V**.
4.  Wait for a few seconds. The mock simulation will randomly trigger a dip to **~200V**.
5.  Observe the UI flash **RED** and a new entry appear in the Incident Log.
6.  Check the API logs to see the "High Priority" transaction being dispatched.

---

## 📄 Paper Experiments: PV Inverter Model (OpenModelica)

`iot-simulation/GridSystem.mo` (above) is the demo app's grid/load model and
is unrelated to this. `modelica/PVInverter.mo` is a separate, real
single-diode PV array model built for the Joulet paper's single-inverter
gas experiment (`paper_experiments/single_inverter_hour.py`), which
previously only had a simplified Python approximation
(`iot-simulation/generate_mock_data.py`) with no series/shunt resistance
and no real ODE/DAE solver behind it.

### Install OpenModelica (no working Homebrew formula)

```bash
# download Miniforge (conda) for your architecture, then:
bash Miniforge3-MacOSX-$(uname -m).sh -b -p ./.miniforge
./.miniforge/bin/conda install -y -c conda-forge openmodelica
export PATH="$(pwd)/.miniforge/bin:$PATH"   # put the conda env's compilers on PATH before simulating
omc --version                                # should print something like v1.27.2-cmake
```

The first `omc` run also needs the Modelica Standard Library once:

```bash
echo 'installPackage(Modelica, "4.1.0+maint.om", exactMatch=true);' > /tmp/install_msl.mos
./.miniforge/bin/omc /tmp/install_msl.mos
```

### Simulate and reproduce the table

```bash
# 1. (re)derive the fitted series/shunt resistance (Rs, Rp) for the panel
#    -> modelica/fitted_params.json
.miniforge/bin/pip install -q numpy scipy matplotlib
.miniforge/bin/python modelica/fit_params.py

# 2. validate: STC peak power ~4.9 kW, I-V/P-V curve with MPP marked
#    (modelica/pv_iv_curve.png), and 0-5.5 kW / non-negative bounds check
.miniforge/bin/python modelica/validate_pv.py

# 3. run the 8 h / 1 Hz OpenModelica simulation and write
#    iot-simulation/mock_data/modelica_pv.csv
.miniforge/bin/python modelica/run_pv.py

# 4. rerun the paper's single-inverter table against both inputs
cd paper_experiments
../.miniforge/bin/python single_inverter_hour.py --hour 11 --seeds 0,1,2,3,4 --source both
```

Step 4 prints a table comparing the Python generator and the real Modelica
model across 5 seeds; `--source modelica` reads `modelica_pv.csv` at its
native 1 Hz, `--source python` keeps the original zero-order-hold behavior
over `realistic_sunny.csv` unchanged.

---

**License**: MIT
