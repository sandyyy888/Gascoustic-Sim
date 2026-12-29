"""Column numbers of the flat arrays shared between Python and the compiled kernels.

Every pipe of the network lives in one long set of arrays, separated by ghost cells, so a time
step is a handful of long vectorised loops instead of many short ones.
"""
from collections import namedtuple

NG = 3  # ghost cells on each side of a pipe

# --- cells: conserved state S[row, cell] (per unit volume) + temperature + turbulence energy
RHO, MOM, ENE, SP1, SP2, TEM, TKE = range(7)
NS = 7

# --- cells: work rows W[row, cell]
W_U, W_P, W_C, W_Y1, W_Y2 = range(5)
W_EDGE = 5  # 5 x (left edge, right edge) for rho, u, p, y1, y2
W_L = 15  # state left of face i+1/2 (stored at cell i): rho, u, p, y1, y2
W_R = 20  # state right of face i-1/2 (stored at cell i)
W_F = 25  # face fluxes (stored at the cell right of the face): mass, momentum, energy, y1, y2, k
W_PS = 31  # face pressure, for the wall reaction in tapered ducts
W_FLAT = 32
W_RCP = 33  # rho cp, for the unsteady wall heat flux
W_RATE = 34  # wave speed / cell size at each face
W_OU = 35  # random process of the turbulent stress on each face
W_STR = 36  # turbulent stress itself, Pa
NW = 37

# --- cells: geometry and transport coefficients G[row, cell]
(G_IDX, G_AF, G_IV, G_DA, G_DL, G_FA, G_FB, G_HC, G_TW, G_VR, G_KR, G_DH, G_RGH, G_KB, G_HM,
 G_U2, G_RES, G_DISP, G_SHAPE, G_REACT, G_FM, G_AC, G_PK, G_KD, G_K2) = range(25)
NGEO = 25  # G_PK, G_KD: production and decay coefficients of turbulence; G_K2: its running mean

# --- nodes
(N_WALL, N_VOLUME, N_JUNCTION, N_ATMOSPHERE) = range(4)
(NI_KIND, NI_P0, NI_NP, NI_CYL, NI_K0, NI_NK, NI_FUEL) = range(7)
NNI = 7  # NI_FUEL: injector that feeds this node, or -1
(NF_M, NF_E, NF_M1, NF_M2, NF_V, NF_T, NF_P, NF_PDOT, NF_HA, NF_TW, NF_PBAR, NF_Y1, NF_Y2,
 NF_R, NF_CP, NF_DM, NF_DE, NF_DM1, NF_DM2, NF_TAMB, NF_DV, NF_TBURN, NF_K, NF_DONE) = range(24)
NNF = 24  # NF_TBURN: temperature of the not yet scavenged burned gas in a chamber; NF_K: turbulence energy per kg

# --- ports: one pipe end attached to one node
(PI_CELL, PI_FACE, PI_SIGN, PI_NODE, PI_VALVE, PI_RAD, PI_SRC, PI_PIPE, PI_GROUP, PI_FUEL, PI_LAT) = range(11)
NPI = 11  # PI_GROUP >= 0: several volumes share this pipe end (rotary ports); PI_FUEL: injector or -1;
# PI_LAT: window of a three-dimensional chamber this pipe looks into, or -1
(PF_A, PF_KIN, PF_NX, PF_NY, PF_NZ, PF_DELTA, PF_MDOT, PF_V, PF_STRAT, PF_PS, PF_FUEL, PF_T,
 PF_NOISE, PF_SHARE, PF_JUMP, PF_BEND, PF_NS) = range(17)
NPF = 20  # PF_JUMP: pressure step of jets and noise at a junction; PF_NS: four noise filters; PF_BEND: loss of the pipe's bends

# --- valves / variable openings
(V_CONST, V_TABLE, V_CONTROL, V_REED, V_CAM, V_RELIEF) = range(6)
(VI_KIND, VI_CYL, VI_TAB, VI_CTRL, VI_PORT, VI_ROT, VI_TAB2, VI_CTRL2, VI_REF, VI_DYN, VI_SIDE) = range(11)
NVI = 11
# V_CAM: VI_TAB lift over angle, VI_TAB2 effective area over lift, VI_CTRL angle shift, VI_CTRL2 tall cam
# V_RELIEF: VI_REF node whose pressure is watched (or -2 - cell), VI_CTRL duty signal; VI_SIDE watch mode
(WATCH_SENSE, WATCH_INLET, WATCH_DROP, WATCH_VACUUM) = range(4)
(VF_AREA, VF_PHASE, VF_MIN, VF_X, VF_XDOT, VF_OMEGA, VF_DAMP, VF_GAIN, VF_XMAX, VF_WIDTH,
 VF_NOW, VF_REST, VF_DP, VF_RATIO, VF_LMAX, VF_MASS, VF_KC, VF_KS, VF_F0, VF_LASH, VF_HEAD,
 VF_HIT, VF_VSEAT, VF_TAU, VF_P0, VF_P1, VF_SCALE2, VF_EXTRA, VF_CAM, VF_PSIDE, VF_CSIDE, VF_CD2) = range(32)
NVF = 32
# V_CAM: XMAX nominal duration, WIDTH lift at the end of the area table, CAM angle of largest lift,
# KC valve train stiffness, KS spring rate, F0 seat force, HIT impulse of impacts since last read

# --- radiation loads
(R_W, R_V, R_N1, R_D1, R_D2, R_TAU, R_Z, R_H, R_Z0, R_UPREV, R_Y) = range(11)
NRAD = 11

# --- necks: lumped 0D connections between two nodes (tone holes, orifices, jets, reeds, compressors)
(K_A, K_B, K_VALVE, K_RAD, K_SRC, K_KIND, K_CTRL, K_MACH, K_OPEN) = range(9)  # K_MACH: row in turbo arrays
NKI = 9  # K_OPEN: +1 if node b is the open air the neck radiates into, -1 if node a is
(NK_PLAIN, NK_JET, NK_COMPRESSOR, NK_TURBINE, NK_BLOWER, NK_SPEAKER) = range(6)
(KF_AREA, KF_LEN, KF_CDF, KF_CDR, KF_MDOT, KF_DP, KF_AEFF, KF_ALPHA, KF_BETA, KF_RHO, KF_Q,
 KF_P1, KF_P2, KF_P3, KF_P4, KF_P5, KF_P6, KF_P7, KF_P8, KF_S1, KF_S2, KF_S3, KF_RV, KF_KAPPA, KF_DH, KF_NOISE, KF_DUCT, KF_PR, KF_INA, KF_INB, KF_NS) = range(31)
NKF = 34  # KF_DH: work done on each kilogram that passes, J/kg; KF_DUCT: area of the pipes around it;
# KF_INA, KF_INB: 1 / area of the pipe that runs straight into the neck on each side, 0 if there is none

# --- turbomachines and blowers: a neck plus a place on a shaft
(TI_KIND, TI_NECK, TI_ROT, TI_CTRL, TI_MAP) = range(5)
NTI = 5
(TF_RATIO, TF_R, TF_ETA, TF_NMAX, TF_AREA, TF_VD, TF_LEAK, TF_MECH, TF_LOBES, TF_PINT, TF_PULS, TF_PHASE,
 TF_PR, TF_EFF, TF_MC, TF_SPEED, TF_TORQUE, TF_SURGE, TF_BLADES, TF_WHINE, TF_TREF, TF_PREF, TF_EFFI) = range(23)
NTF = 23
MAP_NS, MAP_NM = 21, 41  # compressor map grid: speeds x flows
MAP_LO, MAP_HI = -0.4, 1.1  # flow axis in units of the choking flow of each speed line

# --- cylinders / chambers
(C_PISTON, C_ROTARY, C_OPPOSED) = range(3)
(CI_KIND, CI_NODE, CI_FIRED, CI_CYCLES, CI_COMB, CI_CASE, CI_FUEL, CI_ROT, CI_ROT2, CI_PLUGS, CI_KNOCKED, CI_SPARKMODE) = range(12)
NCI = 12
(F_PREMIXED, F_PORT, F_DIRECT) = range(3)  # how fuel gets in
(CF_AP, CF_R, CF_L, CF_OFF, CF_VC, CF_PHASE, CF_PERIOD, CF_BORE, CF_ANG, CF_THPREV, CF_VDISP,
 CF_AHEAD, CF_APIST, CF_THEAD, CF_TPIST, CF_TLINER, CF_HMULT, CF_COVOL, CF_HCOEF,
 CF_IVC, CF_EVO,  # angles: chamber closed / exhaust opens
 CF_SPARK, CF_CA50SET, CF_DELAY, CF_DUR, CF_WM, CF_ETA, CF_COV, CF_TURB, CF_TRAVEL,  # combustion settings
 CF_HVAP, CF_INJ, CF_INJDONE,
 CF_THIGN, CF_TIGN, CF_PIGN, CF_RHOIGN, CF_MF0, CF_XB, CF_CA50, CF_RAND1, CF_RAND2,  # this cycle's burn
 CF_FRE, CF_FME, CF_FMB, CF_KNOCK,
 CF_TIVC, CF_PIVC, CF_VIVC, CF_RES, CF_WORK, CF_QWACC, CF_PMAXACC, CF_TMAXACC,
 CF_IMEP, CF_PMAX, CF_TMAX, CF_MAIR, CF_VE, CF_FUELCYC, CF_QW, CF_CA50OUT, CF_KNOCKOUT,  # last full cycle
 CF_TEXH, CF_FUELACC,
 CF_RATIO, CF_RATIO2, CF_R2, CF_L2, CF_PHASE2, CF_TH2, CF_AP2,  # shaft ratio, second piston
 CF_KM, CF_KT, CF_TUMB, CF_UP, CF_SPM,  # mean-flow and turbulence energy per kg, tumble, u', mean piston speed
 CF_KNOCKC, CF_MEND, CF_POSC, CF_VOSC, CF_RETARD, CF_KSTEP,  # end-gas burn, pressure ringing, knock control
 CF_SOI, CF_DOI, CF_PILOT, CF_PLEAD, CF_LAMBDA, CF_OCT, CF_FRAC, CF_PREMIX,  # injection
 CF_QHEAD, CF_QPIST, CF_QLIN, CF_SIDE, CF_SLAP, CF_MREC, CF_MSTART, CF_CREV, CF_FUELB, CF_CA10, CF_CA90, CF_CA10O, CF_CA90O, CF_TCOOL, CF_RHEAD, CF_RPIST, CF_RLIN,
 CF_UPIGN, CF_TSHARE, CF_BURNED, CF_QNOW) = range(112)
NCF = 112  # CF_TSHARE: share of the inflow's energy that the ports turn into tumble; BURNED: share of this
# cycle's fuel burned so far; QNOW: heat flow to the walls, W
(B_NONE, B_WIEBE, B_FLAME, B_DIESEL) = range(4)

# --- shafts, one row each; row 0 is the main engine shaft
(X_ANGLE, X_OMEGA, X_MODE, X_INERTIA, X_TGAS, X_TFRIC, X_TLOAD, X_TNET, X_REVS, X_FA, X_FB,
 X_FC, X_FD, X_VDISP, X_STROKE, X_NREV, X_TAVG, X_CUT, X_LOADSPD, X_TEXT, X_ENGINE, X_ACC,
 X_SRPM, X_FUELCUT, X_LIMFUEL, X_TEXTAVG, X_TSHOW, X_POWER) = range(28)
NX = 28  # X_ENGINE: has pistons; X_SRPM: slot in ctrl with the speed a dyno holds; X_ACC: accessory
# torque at 6000 rpm; X_TSHOW: gas torque of the last step; X_LIMFUEL: the limiter cuts fuel instead of spark; X_TEXT: turbos, blowers, loads
REV_WRAP = 4320.0  # shaft angles restart here: a multiple of 360, 720, 1080 and 1440 degrees
(MODE_DYNO, MODE_FREE) = range(2)

# --- loads on shafts
(L_POWER, L_MOTOR, L_ROAD) = range(3)
(LI_KIND, LI_ROT, LI_CTRL, LI_CTRL2) = range(4)
NLI = 4
(LF_T, LF_REF, LF_EXP, LF_RATIO, LF_P, LF_NOW, LF_DRAG, LF_ROLL, LF_BRAKE, LF_WHEEL) = range(10)
NLF = 10

# --- couplings between shafts that may slip
(QI_A, QI_B, QI_CTRL, QI_CRATIO) = range(4)
NQI = 4
(QF_T, QF_RATIO, QF_NOW, QF_SLIP, QF_EFF) = range(5)
NQF = 5

# --- injectors that feed a node or a pipe end
(JF_LAMBDA, JF_FILM, JF_TAU, JF_MASS, JF_RICH, JF_HV, JF_FLOWREF, JF_USED) = range(8)
NJF = 8  # LAMBDA: factor on the live control; MASS: fuel on the wall; HV: enthalpy of the vapour;
# RICH, FLOWREF: richer by RICH below the air flow FLOWREF (carburettors); USED: fuel since last read
(JI_CTRL,) = range(1)
NJI = 1

# --- chambers whose sound field is resolved in three dimensions
(AI_A, AI_B) = range(2)  # faces: cells on both sides
(AF_AL, AF_Q, AF_RES, AF_K) = range(4)  # area / length, volume flow, linear and quadratic resistance
NAF = 4
(CL_P, CL_IV, CL_Q, CL_R) = range(4)  # cells: pressure deviation, 1/volume, inflow of ports, net inner inflow
NCL = 4
(GI_NODE, GI_FIRST, GI_N) = range(3)  # windows: node, range in the list of cells a pipe end covers
(GF_P, GF_R, GF_IV, GF_Q) = range(4)  # mean pressure deviation, its rate, 1/volume, inflow of this step
(OI_NODE, OI_C0, OI_C1, OI_F0, OI_F1) = range(5)  # chambers: node, ranges of cells and faces
# cham_f: sqrt(sum of face area / length over cell volume, halved), 1/m: sets the stable step

# --- live controls (written by Python, low-pass filtered inside the kernel)
(U_RPM, U_THROTTLE, U_SPARK, U_LAMBDA, U_LOAD, U_IGN, U_FUEL, U_LIMIT, U_BLOW, U_WASTEGATE,
 U_STARTER, U_IDLE, U_SPARE) = range(13)
ENGINE_CONTROLS = ("rpm", "throttle", "spark", "lambda", "load", "ign", "fuel", "limit", "starter", "idle")
U_USER = 16  # first general-purpose control (tone holes, user valves)
NU = 256

# --- perforated couplings between two pipes, one row per coupled cell pair
(HI_A, HI_B) = range(2)
(HF_AREA, HF_LEN, HF_V, HF_CD, HF_RES, HF_GRAZE) = range(6)
NHF = 6

# --- probes
(P_PIPE, P_NODE, P_TAP) = range(3)  # tap: (P_TAP, row, array, column)
(A_NODE, A_VALVE, A_NECK, A_CYL, A_ROT, A_TURBO, A_PORT, A_LOAD, A_CLUTCH, A_CTRL) = range(10)  # arrays a tap can read
PROBE_CH = 7  # p, T, rho, u, y1, y2, turbulence energy
SRC_CH = 4  # volume flow out, exit velocity, exit density, exit temperature
# structure-borne excitation: gas force, knock ringing, valve impacts, piston slap, wheel tones
(M_GAS, M_KNOCK, M_VALVE, M_SLAP, M_TONE) = range(5)
NM = 5

# --- diagnostics
(D_FLOOR, D_MAXMACH, D_NSUB, D_TIME, D_MAXT, D_FRAME, D_RATE, D_COLD) = range(8)
ND = 8

Model = namedtuple("Model", (
    "S Z W G TH DIS modes "
    "pipe_i ports_i ports_f nodes_i nodes_f nk_list valves_i valves_f tabs rad "
    "necks_i necks_f cyl_i cyl_f crank ctrl ctrl_f ctrl_tau perf_i perf_f probes_i probes_f "
    "react diag amb hist turbo_i turbo_f maps loads_i loads_f links_i links_f inj_i inj_f "
    "lat_i lat_f lat_c win_i win_f win_l cham_i cham_f rnd").split())
