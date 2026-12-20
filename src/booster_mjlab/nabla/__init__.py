"""∇Mimic (∇PO) policies in our tools: load a run's actor, rebuild its observation from mjlab state.

The K1 task trained in ∇PO lives in ``nabla/`` (its own project); this package only reads what it writes, so it needs
neither JAX nor nablapo (notes/plans/nablamimic_plan.md, phase 5).
"""
