# SAT and SAB vertex persistence fixture

## 1. Octagonal prism fixture

The fixture is an octagonal prism authored for this test. The XY profile vertices in millimetres are `(-3, -2)`, `(-2, -3)`, `(2, -3)`, `(3, -2)`, `(3, 2)`, `(2, 3)`, `(-2, 3)`, and `(-3, 2)`. The end faces are at Z = −1 mm and Z = 1 mm. The closed body has 16 distinct vertices, planar surfaces and an identity transform. The SAT records that transform explicitly.

ezdxf 1.4.5 generated the ACIS700 SAT body before saving it in an R2010 DXF with millimetre units. The reopened DXF contained the same SAT records after trimming trailing whitespace. ezdxf decoded those records, confirmed the transform is identity, and exported the ACIS700 SAB with the redundant transform omitted. This pair exercises the SAT-to-SAB comparator through a DXF round trip.

The authored fixture geometry uses the [repository MIT licence](../../../LICENSE). The format writer was [ezdxf](https://github.com/mozman/ezdxf) by Manfred Moitzi.

| File | SHA-256 |
| --- | --- |
| `before-save.sat` | `e81335a17b2aa940e86599790b4f128382b7dc72acf1ce797b00259152a2b4a6` |
| `after-reopen.sab` | `25cef7a31ed37226f8127622999230bfef2218d833e9d363209a6732ed45784b` |

## 2. Native circular sweep fixture

1. The repository's modeling-capabilities trial generated a plate from its synthetic sketch and dimension handoff in OpenCADStudio. The trial's native modeling script changed the first bore to 12 mm and saved the resulting DWG. Its exchange script used OpenCADStudio's DXF export to save the model in an R2018 drawing with millimetre units.
2. The test input `native-circular-sweep.sab` is the unchanged ACIS700 payload from modelspace solid `7F` in the archived `edit.dxf`. That drawing's SHA-256 is `449a80e468156b2bebb2cf77e89c0a74add8000fb53806114571cee99a728ded`. The test input's SHA-256 is `a60eca23addd87468e47dabce28447c9532c090b1f6cf1d8995e8815b00bbf24`. The payload retains the native writer metadata.
3. The test input has coplanar cap partitions, full and split circular cap edges, cylindrical seams and a polygon through-slot. Its authored geometry uses the [repository MIT licence](../../../LICENSE). The tests write independent disposable DXFs with the payload and a test material assignment.
