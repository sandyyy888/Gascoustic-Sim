"""Column numbers of the flat arrays shared between Python and the compiled kernels.

Every pipe of the network lives in one long set of arrays, separated by ghost cells, so a time
step is a handful of long vectorised loops instead of many short ones.
"""
from collections import namedtuple

NG = 3  # ghost cells on each side of a pipe

# --- cells: conserved state S[row, cell] (per unit volume) + temperature
RHO, MOM, ENE, SP1, SP2, TEM = range(6)
NS = 6

# --- cells: work rows W[row, cell]
W_U, W_P, W_C, W_Y1, W_Y2 = range(5)
W_EDGE = 5  # 5 x (left edge, right edge) for rho, u, p, y1, y2
W_L = 15  # state left of face i+1/2 (stored at cell i): rho, u, p, y1, y2
W_R = 20  # state right of face i-1/2 (stored at cell i)
W_F = 25  # face fluxes (stored at the cell right of the face): mass, momentum, energy, y1, y2
W_PS = 30  # face pressure, for the wall reaction in tapered ducts
W_FLAT = 31
W_RCP = 32  # rho cp, for the unsteady wall heat flux
W_RATE = 33  # wave speed / cell size at each face
NW = 34

# --- cells: geometry and transport coefficients G[row, cell]
(G_IDX, G_AF, G_IV, G_DA, G_DL, G_FA, G_FB, G_HC, G_TW, G_VR, G_KR, G_DH, G_RGH, G_KB, G_HM,
 G_U2, G_RES, G_DISP, G_SHAPE, G_REACT, G_FM, G_AC) = range(22)
NGEO = 22

# --- nodes
(N_WALL, N_VOLUME, N_JUNCTION, N_ATMOSPHERE) = range(4)
(NI_KIND, NI_P0, NI_NP, NI_CYL, NI_K0, NI_NK) = range(6)
NNI = 6
(NF_M, NF_E, NF_M1, NF_M2, NF_V, NF_T, NF_P, NF_PDOT, NF_HA, NF_TW, NF_PBAR, NF_Y1, NF_Y2,
 NF_R, NF_CP, NF_DM, NF_DE, NF_DM1, NF_DM2, NF_TAMB, NF_DV, NF_TBURN) = range(22)
NNF = 22  # NF_TBURN: temperature of the not yet scavenged burned gas in a chamber

# --- ports: one pipe end attached to one node
(PI_CELL, PI_FACE, PI_SIGN, PI_NODE, PI_VALVE, PI_RAD, PI_SRC, PI_PIPE, PI_GROUP) = range(9)
NPI = 9  # PI_GROUP >= 0: several volumes share this pipe end (rotary ports)
(PF_A, PF_KIN, PF_NX, PF_NY, PF_NZ, PF_DELTA, PF_MDOT, PF_V, PF_STRAT, PF_PS, PF_FUEL, PF_T,
 PF_NOISE, PF_SHARE) = range(14)
NPF = 14

# --- valves / variable openings
(V_CONST, V_TABLE, V_CONTROL, V_REED) = range(4)
(VI_KIND, VI_CYL, VI_TAB, VI_CTRL, VI_PORT) = range(5)
NVI = 5
(VF_AREA, VF_PHASE, VF_MIN, VF_X, VF_XDOT, VF_OMEGA, VF_DAMP, VF_GAIN, VF_XMAX, VF_WIDTH,
 VF_NOW, VF_REST, VF_DP) = range(13)
NVF = 13

# --- radiation loads
(R_W, R_V, R_N1, R_D1, R_D2, R_TAU, R_Z, R_H, R_Z0, R_UPREV, R_Y) = range(11)
NRAD = 11

# --- necks: lumped 0D connections between two nodes (tone holes, orifices, jets, reeds, compressors)
(K_A, K_B, K_VALVE, K_RAD, K_SRC, K_KIND, K_CTRL) = range(7)
NKI = 7
(NK_PLAIN, NK_JET, NK_COMPRESSOR, NK_TURBINE) = range(4)
(KF_AREA, KF_LEN, KF_CDF, KF_CDR, KF_MDOT, KF_DP, KF_AEFF, KF_ALPHA, KF_BETA, KF_RHO, KF_Q,
 KF_P1, KF_P2, KF_P3, KF_P4, KF_P5, KF_P6, KF_P7, KF_P8, KF_S1, KF_S2, KF_S3, KF_RV, KF_KAPPA) = range(24)
NKF = 24

# --- cylinders / chambers
(C_PISTON, C_ROTARY) = range(2)
(CI_KIND, CI_NODE, CI_FIRED, CI_CYCLES, CI_COMB, CI_CASE, CI_FUEL) = range(7)
NCI = 7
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
 CF_TEXH, CF_FUELACC) = range(65)
NCF = 65
(B_NONE, B_WIEBE, B_FLAME, B_DIESEL) = range(4)

# --- crank
(X_ANGLE, X_OMEGA, X_MODE, X_INERTIA, X_TGAS, X_TFRIC, X_TLOAD, X_TNET, X_REVS, X_FA, X_FB,
 X_FC, X_FD, X_VDISP, X_STROKE, X_NREV, X_TAVG, X_CUT, X_LOADSPD) = range(19)
NX = 19
(MODE_DYNO, MODE_FREE) = range(2)

# --- live controls (written by Python, low-pass filtered inside the kernel)
(U_RPM, U_THROTTLE, U_SPARK, U_LAMBDA, U_LOAD, U_IGN, U_FUEL, U_LIMIT, U_BLOW, U_WASTEGATE,
 U_STARTER, U_IDLE, U_SPARE) = range(13)
ENGINE_CONTROLS = ("rpm", "throttle", "spark", "lambda", "load", "ign", "fuel", "limit", "starter", "idle")
U_USER = 16  # first general-purpose control (tone holes, user valves)
NU = 48

# --- perforated couplings between two pipes, one row per coupled cell pair
(HI_A, HI_B) = range(2)
(HF_AREA, HF_LEN, HF_V, HF_CD, HF_RES, HF_GRAZE) = range(6)
NHF = 6

# --- probes
(P_PIPE, P_NODE) = range(2)
PROBE_CH = 6  # p, T, rho, u, y1, y2
SRC_CH = 4  # volume flow out, exit velocity, exit density, exit temperature

# --- diagnostics
(D_FLOOR, D_MAXMACH, D_NSUB, D_TIME, D_MAXT, D_FRAME, D_RATE) = range(7)
ND = 7

Model = namedtuple("Model", (
    "S Z W G TH DIS modes "
    "pipe_i ports_i ports_f nodes_i nodes_f nk_list valves_i valves_f tabs rad "
    "necks_i necks_f cyl_i cyl_f crank ctrl ctrl_f perf_i perf_f probes_i probes_f "
    "react diag amb hist").split())
