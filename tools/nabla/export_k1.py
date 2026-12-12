"""Export the K1 of the deployable tracking task for ∇Mimic / ∇PO (notes/plans/nablamimic_plan.md, Phase 1).

∇PO builds its physics from a compiled MuJoCo model, so the K1 it trains must be the K1 our tracker trained on: the
task's actuators (gains, armature, effort limits), collision geoms and contact settings, and the floor and solver
settings that `sim2sim` uses. This writes, from mjlab's own config (nothing re-typed):

  OUT/k1_nabla.xml   robot + floor; every contact pair MuJoCo would create written as an explicit <pair> with the
                     parameters MuJoCo would mix for it (∇PO / NablaEngine work on explicit pairs), all geoms
                     contype = conaffinity = 0; position actuators as the task defines them
  OUT/meshes/        the K1 meshes the XML refers to
  OUT/k1_nabla.json  joint order, kp / kd / effort / armature, default pose, action scale, torque-speed curves, the
                     body order of our motion .npz files, foot geoms, anchor

    uv run python tools/nabla/export_k1.py --out ~/robotics/data/nabla/k1 [--check]

--check compares the original model with the exported one: mass matrix, bias forces and hand-end positions at random
states, and the first 0.5 s of a PD hold with a push (contacts in). Both differences should be at rounding level.
"""

import argparse
import itertools
import json
import re
import shutil
import subprocess
from pathlib import Path

import mujoco
import numpy as np

import booster_mjlab.tasks  # noqa: F401  (task registry)
from booster_mjlab.robots.booster_k1.k1_constants import K1_XML
from booster_mjlab.scripts.export_web_demo import (
    CCD_ITERATIONS,
    FLOOR_SOLIMP,
    FLOOR_SOLREF,
    LS_ITERATIONS,
    SIM_TIMESTEP,
    SOLVER_ITERATIONS,
)
from mjlab.tasks.registry import load_env_cfg

TASK = "Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation"
ANCHOR = "Trunk"
FOOT_GEOMS = ("left_foot_collision", "right_foot_collision")
MINVAL = 1e-15  # mjMINVAL


def build_spec(task):
    """The task's robot spec + sim2sim's floor and solver options (scripts/sim2sim.py: build_sim)."""
    robot_cfg = load_env_cfg(task).scene.entities["robot"]
    spec = robot_cfg.build().spec
    for texture in list(spec.textures):
        spec.delete(texture)
    for material in list(spec.materials):
        material.textures = [""] * len(material.textures)
    floor = spec.worldbody.add_geom(name="floor", type=mujoco.mjtGeom.mjGEOM_PLANE, size=[0, 0, 0.05],
                                    rgba=[0.9, 0.9, 0.9, 1], contype=1, conaffinity=1, condim=3, priority=0,
                                    friction=[0.01, 0.01, 0.01], solmix=1.0)
    floor.solref[:] = FLOOR_SOLREF
    floor.solimp[:] = FLOOR_SOLIMP
    opt = spec.option
    opt.timestep = SIM_TIMESTEP
    opt.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST
    opt.solver = mujoco.mjtSolver.mjSOL_NEWTON
    opt.cone = mujoco.mjtCone.mjCONE_PYRAMIDAL
    opt.iterations = SOLVER_ITERATIONS
    opt.ls_iterations = LS_ITERATIONS
    opt.ccd_iterations = CCD_ITERATIONS
    opt.impratio = 1.0
    reorder_actuators(spec)
    return robot_cfg, spec


ACT_FIELDS = ("trntype", "dyntype", "gaintype", "biastype", "gainprm", "biasprm", "dynprm", "gear", "ctrllimited",
              "ctrlrange", "forcelimited", "forcerange", "actlimited", "actrange", "actdim", "actearly", "lengthrange",
              "cranklength", "group", "inheritrange")


def reorder_actuators(spec):
    """Re-add the actuators in joint order. mjlab adds them grouped by actuator config (knees, hip yaw, ...), but ∇PO
    takes actuator i to drive the i-th hinge (qpos[7 + i]), like Menagerie's G1, and our policy's actions are in joint
    order too."""
    joints = [j.name for j in spec.joints if j.type == mujoco.mjtJoint.mjJNT_HINGE]
    acts = {a.target: a for a in spec.actuators}
    assert sorted(acts) == sorted(joints), (sorted(acts), sorted(joints))
    saved = []
    for j in joints:
        a = acts[j]
        saved.append((a.name, j, {f: np.array(getattr(a, f)).copy() if hasattr(getattr(a, f), "__len__")
                                  else getattr(a, f) for f in ACT_FIELDS if hasattr(a, f)}))
    for a in list(spec.actuators):
        spec.delete(a)
    for name, target, fields in saved:
        a = spec.add_actuator(name=name or target, target=target)
        for f, v in fields.items():
            if isinstance(v, np.ndarray):
                getattr(a, f)[:] = v
            else:
                setattr(a, f, v)


def mixed_params(m, g1, g2):
    """The contact parameters MuJoCo gives a dynamic contact between geoms g1 and g2 (engine_collision_driver.c,
    mj_contactParam): the higher priority wins; equal priority: condim and friction take the maximum, solref / solimp
    are mixed with weights solmix1 / (solmix1 + solmix2) (solref elementwise min if either is a direct one), margin and
    gap take the maximum."""
    p1, p2 = m.geom_priority[g1], m.geom_priority[g2]
    if p1 != p2:
        g = g1 if p1 > p2 else g2
        fr = m.geom_friction[g]
        return dict(condim=int(m.geom_condim[g]), friction=[fr[0], fr[0], fr[1], fr[2], fr[2]],
                    solref=m.geom_solref[g].tolist(), solimp=m.geom_solimp[g].tolist(),
                    margin=float(m.geom_margin[g]), gap=float(m.geom_gap[g]))
    s1, s2 = m.geom_solmix[g1], m.geom_solmix[g2]
    if s1 < MINVAL and s2 < MINVAL:
        mix = 0.5
    elif s1 < MINVAL:
        mix = 0.0
    elif s2 < MINVAL:
        mix = 1.0
    else:
        mix = s1 / (s1 + s2)
    r1, r2 = m.geom_solref[g1], m.geom_solref[g2]
    if r1[0] > 0 and r2[0] > 0:
        solref = mix * r1 + (1 - mix) * r2
    else:
        solref = np.minimum(r1, r2)
    solimp = mix * m.geom_solimp[g1] + (1 - mix) * m.geom_solimp[g2]
    fr = np.maximum(m.geom_friction[g1], m.geom_friction[g2])
    return dict(condim=int(max(m.geom_condim[g1], m.geom_condim[g2])), friction=[fr[0], fr[0], fr[1], fr[2], fr[2]],
                solref=solref.tolist(), solimp=solimp.tolist(),
                margin=float(max(m.geom_margin[g1], m.geom_margin[g2])),
                gap=float(max(m.geom_gap[g1], m.geom_gap[g2])))


def contact_pairs(m):
    """Every geom pair MuJoCo's collision filter lets collide: contype / conaffinity compatible, different bodies, not
    parent-child (filterparent; the world is nobody's parent here), not excluded, not both on the world."""
    excluded = {(int(m.exclude_signature[i] >> 16), int(m.exclude_signature[i] & 0xFFFF)) for i in range(m.nexclude)}
    filter_parent = not (m.opt.disableflags & mujoco.mjtDisableBit.mjDSBL_FILTERPARENT)
    out = []
    for g1, g2 in itertools.combinations(range(m.ngeom), 2):
        if not ((m.geom_contype[g1] & m.geom_conaffinity[g2]) or (m.geom_contype[g2] & m.geom_conaffinity[g1])):
            continue
        b1, b2 = int(m.geom_bodyid[g1]), int(m.geom_bodyid[g2])
        if b1 == b2 or (b1 == 0 and b2 == 0):
            continue
        w1, w2 = int(m.body_weldid[b1]), int(m.body_weldid[b2])
        if filter_parent and w1 and w2 and (int(m.body_weldid[m.body_parentid[w1]]) == w2
                                            or int(m.body_weldid[m.body_parentid[w2]]) == w1):
            continue
        if (min(b1, b2), max(b1, b2)) in excluded:
            continue
        out.append((g1, g2))
    return out


def to_explicit_pairs(spec, m):
    """Write contact_pairs(m) into the spec as <pair>s (names <geom1>__<geom2>; the floor second, so the foot-floor
    pairs are <side>_foot_collision__floor) and switch every geom's contype / conaffinity off."""
    pairs = contact_pairs(m)
    for g1, g2 in pairs:
        n1, n2 = m.geom(g1).name, m.geom(g2).name
        if n1 == "floor":
            n1, n2 = n2, n1
        p = mixed_params(m, g1, g2)
        spec.add_pair(name=f"{n1}__{n2}", geomname1=n1, geomname2=n2, condim=p["condim"], friction=p["friction"],
                      solref=p["solref"], solimp=p["solimp"], margin=p["margin"], gap=p["gap"])
    for g in spec.geoms:
        g.contype = 0
        g.conaffinity = 0
    return pairs


def fuse_welded_bodies(spec, m):
    """Mark every jointless body (the hand end balls) with a site at its origin, named <body>_site, for MuJoCo to fuse
    into their parents when the exported XML loads (main() sets compiler fusestatic in the file; MuJoCo 3.11's to_xml
    of a fused spec misplaces the moved geoms and sites, so the file itself stays unfused): NablaEngine wants exactly one joint per body,
    and fusing keeps the geoms; their mass and inertia are made explicit first so they carry over. The explicit pairs were taken from the unfused model, so contacts are
    unchanged. Returns the fused body names."""
    fused = []
    for b in spec.bodies:
        if b.name and b.name != "world" and not b.joints and b.parent and b.parent.name != "world":
            b.add_site(name=f"{b.name}_site", pos=[0, 0, 0], size=[0.005, 0, 0], group=4)
            # The end balls get their mass from their sphere geom, which stops counting once the geom sits on a body
            # with an explicit inertial (the hand): write their compiled inertial explicitly so fusing adds it.
            i = m.body(b.name).id
            b.explicitinertial = True
            b.mass = float(m.body_mass[i])
            b.ipos = m.body_ipos[i].copy()
            b.iquat = m.body_iquat[i].copy()
            b.inertia = m.body_inertia[i].copy()
            fused.append(b.name)
    return fused


def resolve(table, names):
    """{regex: value} -> per-name values (first match, like mjlab's config dicts)."""
    out = []
    for n in names:
        v = next((val for expr, val in table.items() if re.fullmatch(expr, n)), None)
        if v is None:
            raise SystemExit(f"no entry for {n} in {table}")
        out.append(float(v))
    return out


def metadata(m, robot_cfg, env_cfg):
    act_joints = [m.joint(m.actuator_trnid[i, 0]).name for i in range(m.nu)]
    kp = m.actuator_gainprm[:, 0].tolist()
    kd = (-m.actuator_biasprm[:, 2]).tolist()
    effort = [float(m.actuator_forcerange[i, 1]) if m.actuator_forcelimited[i] else
              float(m.jnt_actfrcrange[m.actuator_trnid[i, 0], 1]) for i in range(m.nu)]
    armature = [float(m.dof_armature[m.jnt_dofadr[m.actuator_trnid[i, 0]]]) for i in range(m.nu)]
    q0 = robot_cfg.init_state.joint_pos
    default_pose = resolve({**{re.escape(k): v for k, v in q0.items()}, ".*": 0.0}, act_joints)
    scale = resolve(env_cfg.actions["joint_pos"].scale, act_joints)
    peak, vlim, knee = [], [], []
    for n in act_joints:
        act = next(a for a in robot_cfg.articulation.actuators if any(re.fullmatch(e, n) for e in a.target_names_expr))
        motor = getattr(act, "motor", None)
        v = None if motor is None else motor.velocity_limit
        peak.append(float(act.effort_limit))
        vlim.append(None if v is None or not np.isfinite(v) else float(v))
        knee.append(None if vlim[-1] is None else float(motor.effective_knee_point_velocity))
    bodies = [m.body(b).name for b in range(1, m.nbody)]
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=Path(__file__).parent).stdout.strip()
    except OSError:
        commit = ""
    return {
        "format": "booster_mjlab.k1_nabla/1",
        "task": TASK, "commit": commit,
        "joint_names": act_joints, "kp": kp, "kd": kd, "effort_limit": effort, "armature": armature,
        "default_pose": default_pose, "root_height": float(robot_cfg.init_state.pos[2]),
        "action_scale": scale, "action_offset": "default_pose",
        "torque_speed": {"peak": peak, "velocity_limit": vlim, "knee_velocity": knee,
                         "rule": "limit = peak * clip((velocity_limit - |v|) / (velocity_limit - knee_velocity), 0, 1)"},
        "motion_bodies": bodies,  # body order of the unfused model = our motion .npz files
        "anchor": ANCHOR, "foot_geoms": list(FOOT_GEOMS),
        "control_dt": SIM_TIMESTEP * 4, "sim_dt": SIM_TIMESTEP,
        "soft_joint_limit_factor": 0.9,
    }


def check(m_ref, m_new, meta, steps=100, samples=50, seed=0):
    """Original model (implicit contacts, end-ball bodies) vs exported one (explicit pairs, end balls fused into the
    hands as sites):
      dyn: largest |difference| in the mass matrix and the bias forces (gravity, Coriolis) at random states, and in the
           hand-end positions (body vs site): equal values mean equal rigid-body dynamics;
      roll: largest |qpos| difference over the first 0.5 s of a PD hold of the home pose with a push (contacts in;
           longer rollouts end in a fall, which amplifies rounding differences).
    """
    rng = np.random.default_rng(seed)
    d1, d2 = mujoco.MjData(m_ref), mujoco.MjData(m_new)
    lo, hi = m_ref.jnt_range[1:, 0], m_ref.jnt_range[1:, 1]
    dyn = 0.0
    for _ in range(samples):
        q = np.concatenate([[0, 0, 1.0], rng.normal(size=4), rng.uniform(lo, hi)])
        q[3:7] /= np.linalg.norm(q[3:7])
        v = rng.normal(size=m_ref.nv)
        out = []
        for m, d in ((m_ref, d1), (m_new, d2)):
            d.qpos[:], d.qvel[:] = q, v
            mujoco.mj_forward(m, d)
            M = np.zeros((m.nv, m.nv))
            mujoco.mj_fullM(m, d, M)  # MuJoCo >= 3.11 signature
            if m is m_new:
                hands = [d.site_xpos[m.site(f"{n}_site").id] for n in meta["fused_bodies"]]
            else:
                hands = [d.xpos[m.body(n).id] for n in meta["fused_bodies"]]
            out.append(np.concatenate([M.ravel(), d.qfrc_bias, *hands]))
        dyn = max(dyn, float(np.abs(out[0] - out[1]).max()))
    q0 = np.asarray(meta["default_pose"])
    trajs = []
    for m in (m_ref, m_new):
        d = mujoco.MjData(m)
        d.qpos[2] = meta["root_height"]
        d.qpos[7:] = q0
        traj = []
        for t in range(steps):
            d.ctrl[:] = q0
            if t == 20:
                d.qvel[0] += 0.15  # push the trunk forward
            mujoco.mj_step(m, d)
            traj.append(d.qpos.copy())
        trajs.append(np.array(traj))
    return dyn, float(np.abs(trajs[0] - trajs[1]).max())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--task", default=TASK)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    robot_cfg, spec = build_spec(a.task)
    env_cfg = load_env_cfg(a.task)
    m_ref = spec.compile()
    meta = metadata(m_ref, robot_cfg, env_cfg)
    pairs = to_explicit_pairs(spec, m_ref)
    fused = fuse_welded_bodies(spec, m_ref)
    order = [m_ref.joint(m_ref.actuator_trnid[i, 0]).name for i in range(m_ref.nu)]
    hinges = [m_ref.joint(j).name for j in range(m_ref.njnt) if m_ref.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE]
    assert order == hinges, f"actuators not in joint order: {order}"
    assert all(m_ref.jnt_qposadr[m_ref.actuator_trnid[i, 0]] == 7 + i for i in range(m_ref.nu))
    a.out.mkdir(parents=True, exist_ok=True)
    mesh_src = K1_XML.parent / "meshes"
    shutil.copytree(mesh_src, a.out / "meshes", dirs_exist_ok=True)
    spec.meshdir = "meshes/"
    spec.modelname = "booster_k1_nabla"
    m_new = spec.compile()
    xml = spec.to_xml()
    assert xml.count("<compiler ") == 1
    xml = xml.replace("<compiler ", '<compiler fusestatic="true" ', 1)
    (a.out / "k1_nabla.xml").write_text(xml)
    m_back = mujoco.MjModel.from_xml_path(str(a.out / "k1_nabla.xml"))  # the file loads on its own
    assert m_back.npair == len(pairs) and m_back.nu == m_ref.nu
    floor_pairs = [m_new.pair(i).name for i in range(m_new.npair) if m_new.pair(i).name.endswith("__floor")]
    meta.update(model_bodies=[m_back.body(b).name for b in range(1, m_back.nbody)], fused_bodies=fused,
                fused_sites=[f"{b}_site" for b in fused])
    meta.update(pairs=len(pairs), floor_pairs=floor_pairs,
                foot_floor_pairs=[n for n in floor_pairs if n.split("__")[0] in FOOT_GEOMS])
    (a.out / "k1_nabla.json").write_text(json.dumps(meta, indent=1))
    print(f"wrote {a.out}/k1_nabla.xml ({m_back.nbody - 1} bodies after fusing {fused}, {m_new.nu} actuators, {len(pairs)} pairs, "
          f"{len(floor_pairs)} with the floor) and k1_nabla.json")
    if a.check:
        dyn, roll = check(m_ref, m_back, meta)
        print(f"check: dynamics at random states max |diff| = {dyn:.2e}; first 0.5 s of a PD hold with a push "
              f"max |qpos diff| = {roll:.2e}")

if __name__ == "__main__":
    main()
