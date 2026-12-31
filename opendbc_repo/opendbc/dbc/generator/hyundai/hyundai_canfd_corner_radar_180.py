#!/usr/bin/env python3
import os


HEADER = """VERSION ""


NS_ :
    NS_DESC_
    CM_
    BA_DEF_
    BA_
    VAL_
    CAT_DEF_
    CAT_
    FILTER
    BA_DEF_DEF_
    EV_DATA_
    ENVVAR_DATA_
    ENVVAR_TYPE_
    SGTYPE_
    SGTYPE_VAL_
    BA_DEF_SGTYPE_
    BA_SGTYPE_
    SIG_TYPE_REF_
    VAL_TABLE_
    SIG_GROUP_
    SIG_VALTYPE_
    SIGTYPE_VALTYPE_
    BO_TX_BU_
    BA_DEF_REL_
    BA_REL_
    BA_DEF_DEF_REL_
    BU_SG_REL_
    BU_EV_REL_
    BU_BO_REL_
    SG_MUL_VAL_

BS_:

BU_: XXX RADAR

"""


def write_object_msg(f, addr):
  name = f"CORNER_RADAR_180_OBJECTS_{addr:x}"
  f.write(f"""
BO_ {addr} {name}: 32 RADAR
 SG_ SLOT1_QUAL_LEVEL : 24|7@1+ (1,0) [0|100] "%" XXX
 SG_ SLOT1_AGE : 32|8@1+ (1,0) [0|255] "" XXX
 SG_ SLOT1_MOTION : 40|4@1+ (1,0) [0|15] "" XXX
 SG_ SLOT1_OBJECT_ID : 44|7@1+ (1,0) [0|127] "" XXX
 SG_ SLOT1_WIDTH : 51|7@1+ (0.025,0) [0|3.175] "m" XXX
 SG_ SLOT1_KIND : 60|3@1+ (1,0) [0|7] "" XXX
 SG_ SLOT1_REL_POS_X : 64|13@1+ (0.05,0) [0|409.55] "m" XXX
 SG_ SLOT1_REL_POS_Y : 78|12@1+ (0.05,-102.4) [-102.4|102.35] "m" XXX
 SG_ SLOT1_REL_VEL_X : 91|12@1+ (0.05,-100) [-100|104.75] "m/s" XXX
 SG_ SLOT1_REL_VEL_Y : 104|10@1+ (0.05,-25) [-25|26.15] "m/s" XXX
 SG_ SLOT1_REL_ACCEL_X : 115|9@1- (0.05,0) [-12.8|12.75] "m/s^2" XXX
 SG_ SLOT2_QUAL_LEVEL : 152|7@1+ (1,0) [0|100] "%" XXX
 SG_ SLOT2_AGE : 160|8@1+ (1,0) [0|255] "" XXX
 SG_ SLOT2_MOTION : 168|4@1+ (1,0) [0|15] "" XXX
 SG_ SLOT2_OBJECT_ID : 172|7@1+ (1,0) [0|127] "" XXX
 SG_ SLOT2_WIDTH : 179|7@1+ (0.025,0) [0|3.175] "m" XXX
 SG_ SLOT2_KIND : 188|3@1+ (1,0) [0|7] "" XXX
 SG_ SLOT2_REL_POS_X : 192|13@1+ (0.05,0) [0|409.55] "m" XXX
 SG_ SLOT2_REL_POS_Y : 206|12@1+ (0.05,-102.4) [-102.4|102.35] "m" XXX
 SG_ SLOT2_REL_VEL_X : 219|12@1+ (0.05,-100) [-100|104.75] "m/s" XXX
 SG_ SLOT2_REL_VEL_Y : 232|10@1+ (0.05,-25) [-25|26.15] "m/s" XXX
 SG_ SLOT2_REL_ACCEL_X : 243|9@1- (0.05,0) [-12.8|12.75] "m/s^2" XXX
""")

  f.write(f"""CM_ BO_ {addr} "Objects ahead. On an EV6 with HDA2 most likely from the car's own front camera and not from the corner radars. MOTION: 2 stopped, 3 not seen moving, 5 our way, 8 oncoming, 9 maybe crossing. KIND: 2 car, 3 two-wheeler, not confirmed 1 truck or bus, 5 pedestrian. MOTION, WIDTH and KIND were found by andy741217.";
BA_ "GenMsgCycleTime" BO_ {addr} 30;
""")


if __name__ == "__main__":
  dbc_name = os.path.basename(__file__).replace(".py", ".dbc")
  out_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), dbc_name)
  with open(out_path, "w", encoding="ascii") as f:
    f.write(HEADER)
    f.write('BA_DEF_ BO_  "GenMsgCycleTime" INT 0 100000;\n')
    f.write('BA_DEF_DEF_  "GenMsgCycleTime" 0;\n')
    for addr in range(0x180, 0x185):
      write_object_msg(f, addr)
