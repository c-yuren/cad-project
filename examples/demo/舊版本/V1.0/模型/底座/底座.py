import cadquery as cq


def build(p):
    plate = (cq.Workplane("XY").rect(90, 60).extrude(p["板厚_壓克力"]).edges("|Z").fillet(4)
             .faces(">Z").workplane().pushPoints([(-p["馬達孔距"] / 2, 0), (p["馬達孔距"] / 2, 0)]).hole(3.4)
             .faces(">Z").workplane().pushPoints([(0, 18)]).slot2D(30, 5).cutThruAll())
    return {"底板": plate}
