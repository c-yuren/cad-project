"""示範模型。執行：python model.py ../../exchange（需要 cadquery）"""
import pathlib
import sys

import cadquery as cq
from cadquery.occ_impl.exporters.dxf import DxfDocument

out = pathlib.Path(sys.argv[1])
base = (cq.Workplane("XY").box(40, 30, 4, centered=False)
        .faces(">Z").workplane().pushPoints([(-12, 0), (12, 0)]).hole(3.4))
cq.exporters.export(base, str(out / "DEMO-P-001_base.stl"))
cq.exporters.export(base, str(out / "DEMO-P-001_base.step"))

panel = (cq.Workplane("XY").rect(80, 50).extrude(3)
         .faces(">Z").workplane().pushPoints([(-30, 15), (30, 15), (-30, -15), (30, -15)]).hole(3.2))
dxf = DxfDocument()
dxf.add_layer("CUT", color=1)
dxf.add_shape(panel.section(-1.5), "CUT")
dxf.document.saveas(out / "DEMO-L-001_panel.dxf")
