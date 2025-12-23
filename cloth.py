"""Cloth module.

:author: Maxime Verclytte (mverclytte@stimstudio.com)
:created: 25/04/2025

"""

from __future__ import absolute_import
from __future__ import division
from __future__ import print_function

import math
import re
from collections import OrderedDict

import rig.attribute
import rig.control
import rig.modules.base_module
import rig.utils.facial_rig
import stim
from maya import cmds
from rig.utils import constraint_util
from rig.utils import rig_sets
from rig.utils import surface_util

LOG = stim.get_logger(__name__)

SIDES = "MLR"


class Module(rig.modules.base_module.BaseModule):
    """Control module module class."""

    def __init__(self, *args, **kwargs):
        """Class init."""
        super(Module, self).__init__()
        # custom attr
        self.side = kwargs.get("side", "M")
        self.label = kwargs.get("label", "main")

        # default module variables
        self.display_axis = True
        self.display_label = True
        self.name = "{}_cloth".format(self.side)

        # instance variables
        self.guide_nodes = OrderedDict()
        self.bind_joints = OrderedDict()
        self.anim_ctrls = OrderedDict()

        # custom variables
        self.add_property("mirror", True)
        self.add_property("mirror_fk", True)
        self.add_property("center_setup", False)
        self.add_property("main_controls_hierarchies", 1)
        self.add_property("main_controls_count", 8)
        self.add_property("fk_controls_chains", 0)
        self.add_property("fk_controls_count", 3)
        self.add_property("fk_starts_from_surface_base", True)
        self.add_property("fk_aims_from_surface_end", False)
        self.add_property("collider_system", True)
        self.add_property("collider_precision", 1)
        self.add_property("surface_section_spans", 5)
        self.add_property(
            "main_control_color",
            "pink",
            options=["light_blue", "light_brown", "pink"],
        )
        self.add_property(
            "fk_control_color",
            "light_blue",
            options=["light_blue", "light_brown", "pink"],
        )

        self._inputs["L_collider"] = None
        self._inputs["R_collider"] = None
        self._inputs["M_collider"] = None
        self._inputs["main"] = None

    # Guide Methods ---
    @property
    def guide_data(self):
        """Set the default position for guides."""
        data = OrderedDict()
        data["main"] = {
            "radius": 10,
            "count": self.properties["main_controls_hierarchies"].value,
        }
        data["curve"] = [
            {"translate": [0, 0, 0], "rotate": [0, 0, 0], "radius": 16},
            {"translate": [0, 15, 0], "rotate": [0, 0, 0], "radius": 12},
        ]
        data["fk"] = []
        for i in range(self.properties["fk_controls_chains"].value):
            data["fk"].append({"radius": 10})

        data["fk_base"] = None
        if self.properties["fk_starts_from_surface_base"]:
            data["fk_base"] = 0.2

        data["collider"] = []
        if self.properties["collider_system"].value:
            data["collider"] = [{"radius": 10}]
            if self.side == "M" and not self.properties["center_setup"].value:
                data["collider"].append({"radius": 10})  # 2nd collider guide

        return data

    def build_guide_rig(self):
        """Build rig guides."""
        super(Module, self).build_guide_rig()
        self.guide_nodes.clear()
        self.cvs_count = self.properties["main_controls_count"].value
        self.cvs_count_colliders = self.cvs_count
        if self.properties["collider_system"].value:
            self.cvs_count_colliders = (
                8 + self.properties["collider_precision"].value * 4
            )

        # symmetry ---
        if self.side_bool and self.properties["mirror"].value:
            self.symmetrise()

        # build guides ---
        self.build_surfaces_guides()
        self.build_main_guides()
        self.build_fk_guides()
        if self.properties["collider_system"].value:
            self.build_colliders_guides()
        else:
            self.guide_nodes["colliders"] = []

        # mirror and symmetry guides ---
        fk_chains_root = [sub[0] for sub in self.guide_nodes["fk"]]
        fk_chains_flatten = [
            item for sub in self.guide_nodes["fk"] for item in sub
        ]
        colliders_root = [sub[0] for sub in self.guide_nodes["colliders"]]
        colliders_flatten = [
            item for sub in self.guide_nodes["colliders"] for item in sub
        ]

        # between modules (L/R) ---
        if self.side_bool and self.properties["mirror"].value:
            # mirror ---
            self.mirror_guides_between_modules(
                [self.locator_main], ["translateY"]
            )

            # curves
            cmds.setAttr(self.guide_nodes["curves"][1] + ".scaleX", -1)
            self.mirror_guides_between_modules(self.guide_nodes["curves"])

            # fk
            if self.properties["fk_controls_chains"].value:
                self.mirror_guides_between_modules(fk_chains_flatten)
                self.mirror_guides_between_modules(
                    [self.locator], ["translateY"]
                )

            # colliders
            if self.properties["collider_system"].value:
                self.mirror_guides_between_modules(
                    self.guide_nodes["locators"], ["translate"]
                )
                self.mirror_guides_between_modules(
                    colliders_flatten, ["translate", "rotate"]
                )

        # in module ---
        if self.properties["collider_system"].value:
            # colliders locators ---
            # mirror
            loc_sub_groups = {}
            for side in SIDES:
                sub_name = insert_label_side(self.collider_guides_grp, side)
                loc_grp = cmds.createNode(
                    "transform",
                    name=sub_name,
                    parent=self.collider_guides_grp,
                    skipSelect=True,
                )
                loc_sub_groups[side] = loc_grp

            for loc in self.guide_nodes["locators"]:
                hook = cmds.listRelatives(loc, parent=True)[0]
                loc_label_side = get_label_side(loc)
                if loc_label_side:
                    cmds.parent(hook, loc_sub_groups[loc_label_side])
                    continue
                for side in SIDES:
                    if loc.startswith(side):
                        cmds.parent(hook, loc_sub_groups[side])
                        break

            self.mirror_guides_in_module(
                self.guide_nodes["locators"], ["translate"]
            )

            # symmetry
            cmds.setAttr(loc_sub_groups["R"] + ".scaleX", -1)

            # colliders chains ---
            # mirror
            self.mirror_guides_in_module(
                colliders_flatten, ["translate", "rotate"]
            )

            # symmetry
            for root in colliders_root:
                parent = cmds.listRelatives(root, parent=True)[0]
                label_side = get_label_side(root)
                if label_side == "R" and self.side == "M":
                    cmds.setAttr(parent + ".scaleX", -1)

        if self.properties["mirror_fk"].value and self.guide_data["fk"]:
            # fk ---
            # mirror
            fk_sub_groups = {}
            for side in SIDES:
                sub_name = insert_label_side(self.fk_guides_grp, side)
                fk_grp = cmds.createNode(
                    "transform",
                    name=sub_name,
                    parent=self.fk_guides_grp,
                    skipSelect=True,
                )
                fk_sub_groups[side] = fk_grp

            for jnt in fk_chains_root:
                hook = cmds.listRelatives(jnt, parent=True)[0]
                jnt_label_side = get_label_side(jnt)
                if jnt_label_side:
                    cmds.parent(hook, fk_sub_groups[jnt_label_side])
                    continue
                for side in SIDES:
                    if jnt.startswith(side):
                        cmds.parent(hook, fk_sub_groups[side])
                        break

            self.mirror_guides_in_module(fk_chains_flatten)

            # symmetry
            cmds.setAttr(fk_sub_groups["R"] + ".scaleX", -1)

    def build_surfaces_guides(self):
        # curves + surface
        curves = []
        for i, data in enumerate(self.guide_data["curve"]):
            crv = create_circle_curve(
                name="{}_crv_{}_guideObject".format(self.name, i),
                cvs_count=self.cvs_count_colliders,
                color=self.properties["main_control_color"].value,
                line_width=5,
                radius=data["radius"],
                reverse=self.side_bool,
            )
            cmds.move(*data["translate"], crv, relative=True, objectSpace=True)
            cmds.rotate(*data["rotate"], crv, relative=True, objectSpace=True)
            cmds.parent(crv, self.rig_guides_grp)
            curves.append(crv)
        self.guide_nodes["curves"] = curves

        surface = cmds.loft(
            curves[::-1],
            name="{}_surf_guideObject".format(self.name),
            sectionSpans=self.properties["surface_section_spans"].value,
        )[0]
        cmds.setAttr(surface + ".overrideEnabled", 1)
        cmds.setAttr(surface + ".overrideDisplayType", 2)
        cmds.parent(surface, self.rig_guides_grp)
        cmds.parent(curves[0], curves[1])
        self.guide_nodes["surface"] = surface

    def build_main_guides(self):
        self.main_guides_grp = cmds.createNode(
            "transform",
            name=self.side + "_main_guides_grp",
            parent=self.rig_guides_grp,
            skipSelect=True,
        )
        self.guide_nodes["main"] = []
        for i in range(self.guide_data["main"]["count"]):
            base_name = "{}_main_{}_".format(self.name, i)
            self.locator_main = create_locator(
                name=base_name + "guideObject",
                parent=self.main_guides_grp,
                color="yellow",
                scale=5,
            )
            [
                cmds.setAttr(self.locator_main + ".localScale" + axis, 0)
                for axis in "XY"
            ]
            u = (1 / self.guide_data["main"]["count"]) * i
            create_hook_on_surface(
                surface=self.guide_nodes["surface"],
                uvs=(u, 1),
                child=self.locator_main,
            )

            attrs = [x + y for x in "trs" for y in "xyz"]
            for attr in attrs:
                if attr == "ty":
                    continue
                cmds.setAttr(
                    "{}.{}".format(self.locator_main, attr),
                    lock=True,
                    keyable=False,
                )

            # annotate with label
            pos = get_obj_position(self.locator_main)
            annotation_shape = cmds.annotate(
                self.locator_main, point=pos, text="MAIN_LEVEL_" + str(i)
            )[:-1]  # remove space from returned string
            cmds.setAttr(annotation_shape + ".displayArrow", 0)
            cmds.setAttr(annotation_shape + ".overrideEnabled", True)
            cmds.setAttr(annotation_shape + ".overrideDisplayType", 2)
            annotation = cmds.listRelatives(annotation_shape, parent=True)[0]
            cmds.setAttr(annotation + ".hiddenInOutliner", 1)
            cmds.parent(annotation, self.locator_main)
            cmds.rename(annotation, self.locator_main + "_ann")

            self.guide_nodes["main"].append(self.locator_main)

    def build_fk_guides(self):
        # joints fk
        raw_chains = []
        if self.guide_data["fk"]:
            self.fk_guides_grp = cmds.createNode(
                "transform",
                name=self.side + "_fk_guides_grp",
                parent=self.rig_guides_grp,
                skipSelect=True,
            )

        for i, data in enumerate(self.guide_data["fk"]):
            # create guide joints
            jnts = create_joint_hierarchy(
                base_name="label" + self.name[1:] + "_fk",
                number=2,
                parent=self.fk_guides_grp,
                suffix=str(i + 1) + "_guideObject",
                radius=data["radius"],
                relative=True,
            )

            # hook on surface first joint
            min_dis = cmds.getAttr(self.guide_nodes["curves"][1] + ".minValue")
            fk_chain_count = self.properties["fk_controls_chains"].value
            distance = (
                (self.cvs_count_colliders / (fk_chain_count)) * i + min_dis - 1
            )
            create_hook_on_surface(
                self.guide_nodes["surface"],
                uvs=[0, distance],
                child=jnts[0],
                reset=True,
                attrs=["translate", "rotate"],
                inherits_transform=True,
                child_axis_order="Y-X-Z",
            )

            # pos second joint on surface
            translates = surface_util.parameter_to_point(
                self.guide_nodes["surface"], [1, distance]
            )
            cmds.move(*translates, jnts[1], worldSpace=True)
            attrs = [x + y for x in "rs" for y in "xyz"]
            attrs += ["t" + y for y in "yz"]
            for attr in attrs:
                cmds.setAttr(
                    "{}.{}".format(jnts[1], attr), lock=True, keyable=False
                )

            raw_chains.append(jnts)

        # rename with label
        chains = []
        raw_chains_base = [sublist[0] for sublist in raw_chains]
        labels_data = get_objs_label(raw_chains_base)
        for base, label in labels_data.items():
            end = cmds.listRelatives(base, children=True)[0]
            hook = cmds.listRelatives(base, parent=True)[0]

            nice_label = get_nice_label(label, self.side, force=True)

            new_chain = []
            padding = base.split("_")[-2]
            for obj in [base, end, hook]:
                name = obj.replace("label", nice_label)
                name = name.replace(padding + "_", "")
                new_obj = cmds.rename(obj, name)

                if obj != hook:
                    new_chain.append(new_obj)

            chains.append(new_chain)
        self.guide_nodes["fk"] = chains

        self.guide_nodes["fk_base"] = None
        if self.guide_data["fk_base"]:
            base_name = self.name + "_fk_base_"
            self.locator = create_locator(
                name=base_name + "guideObject",
                parent=self.fk_guides_grp,
                color="red",
                scale=5,
            )
            [
                cmds.setAttr(self.locator + ".localScale" + axis, 0)
                for axis in "XY"
            ]
            create_hook_on_surface(
                surface=self.guide_nodes["surface"],
                uvs=(self.guide_data["fk_base"], 1),
                child=self.locator,
            )

            attrs = [x + y for x in "trs" for y in "xyz"]
            for attr in attrs:
                if attr == "ty":
                    continue
                cmds.setAttr(
                    "{}.{}".format(self.locator, attr),
                    lock=True,
                    keyable=False,
                )

            # annotate with label
            pos = get_obj_position(self.locator)
            annotation_shape = cmds.annotate(
                self.locator, point=pos, text="FK_BASE_LEVEL"
            )[:-1]  # remove space from returned string
            cmds.setAttr(annotation_shape + ".displayArrow", 0)
            cmds.setAttr(annotation_shape + ".overrideEnabled", True)
            cmds.setAttr(annotation_shape + ".overrideDisplayType", 2)
            annotation = cmds.listRelatives(annotation_shape, parent=True)[0]
            cmds.setAttr(annotation + ".hiddenInOutliner", 1)
            cmds.parent(annotation, self.locator)
            cmds.rename(annotation, self.locator + "_ann")

            self.guide_nodes["fk_base"] = self.locator

    def build_colliders_guides(self):
        # locators colliders
        self.collider_guides_grp = cmds.createNode(
            "transform",
            name=self.side + "_collider_guides_grp",
            parent=self.rig_guides_grp,
            skipSelect=True,
        )

        locators = []
        base_name = "{}" + self.name[1:] + "_collider_guideObject"
        labels_data = get_objs_label(
            cmds.ls(self.guide_nodes["curves"][0] + ".cv[*]", flatten=True)
        )
        for cv, label in labels_data.items():
            nice_label = get_nice_label(label, self.side, force=True)
            if get_label_side(nice_label) == "M":
                continue
            locator = create_locator(
                name=base_name.format(nice_label),
                parent=self.collider_guides_grp,
                scale=2.5,
            )

            # create hook on surface
            position = get_obj_position(cv)
            uv = surface_util.point_to_parameter(
                self.guide_nodes["surface"], position
            )
            create_hook_on_surface(
                surface=self.guide_nodes["surface"],
                uvs=uv,
                child=locator,
                attrs=["translate", "rotate"],
                inherits_transform=True,
                child_axis_order="XY-Z",
            )

            attrs = [x + y for x in "rs" for y in "xyz"]
            for attr in attrs:
                cmds.setAttr(
                    "{}.{}".format(locator, attr), lock=True, keyable=False
                )

            # annotate with label
            annotation_shape = cmds.annotate(
                locator, point=position, text=nice_label.upper()
            )[:-1]  # remove space from returned string
            cmds.setAttr(annotation_shape + ".displayArrow", 0)
            cmds.setAttr(annotation_shape + ".overrideEnabled", True)
            cmds.setAttr(annotation_shape + ".overrideDisplayType", 2)
            annotation = cmds.listRelatives(annotation_shape, parent=True)[0]
            cmds.setAttr(annotation + ".hiddenInOutliner", 1)
            cmds.parent(annotation, locator)
            cmds.rename(annotation, locator + "_ann")

            locators.append(locator)
        self.guide_nodes["locators"] = locators

        # joints chains collider
        if self.guide_data["collider"]:
            self.collider_chains_guide_grp = cmds.createNode(
                "transform",
                name=self.side + "_collider_chains_guides_grp",
                parent=self.rig_guides_grp,
                skipSelect=True,
            )
            cmds.parentConstraint(
                self.guide_nodes["curves"][0], self.collider_chains_guide_grp
            )

        collider_chains = []
        collider_guides_count = len(self.guide_data["collider"])
        for i, data in enumerate(self.guide_data["collider"]):
            collider_side = self.side
            if collider_guides_count > 1:
                collider_side = "L" if i == 0 else "R"
            base_name = collider_side + self.name[1:] + "_collider"
            nice_name = get_nice_label(base_name, self.side, force=True)

            chain_guide_grp = cmds.createNode(
                "transform",
                name=nice_name + "_grp",
                parent=self.collider_chains_guide_grp,
                skipSelect=True,
            )
            reset_transforms(chain_guide_grp)

            collider_chain = create_joint_hierarchy(
                base_name=nice_name,
                number=2,
                parent=chain_guide_grp,
                suffix="guideObject",
                radius=data["radius"],
                relative=True,
            )
            attrs = [x + y for x in "s" for y in "xyz"]
            for jnt in collider_chain:
                for attr in attrs:
                    cmds.setAttr(
                        "{}.{}".format(jnt, attr), lock=True, keyable=False
                    )

            # place collider chains
            xform_match_transforms(
                collider_chain[0],
                self.guide_nodes["curves"][0],
                ["translation"],
            )
            value = -self.guide_data["curve"][1]["translate"][1]
            cmds.setAttr(collider_chain[-1] + ".ty", value)

            # connect to locators
            matches = []
            for loc in self.guide_nodes["locators"]:
                loc_side = get_label_side(loc)
                if loc_side == collider_side:
                    matches.append(loc)
            for match in matches:
                neg_name = collider_chain[0] + "_translateY_neg"
                negate = cmds.createNode(
                    "negate", name=neg_name, skipSelect=True
                )
                cmds.connectAttr(collider_chain[0] + ".ty", negate + ".input")
                cmds.connectAttr(negate + ".output", match + ".ty")

            collider_chains.append(collider_chain)
        self.guide_nodes["colliders"] = collider_chains

    def mirror_guides_between_modules(
        self, guides, attrs=("translate", "rotate", "scale")
    ):
        """It goes right to left"""
        for guide in guides:
            match = None
            if self.side != "M" and guide.startswith("R"):
                sym_obj = "L" + guide[1:]
                if cmds.objExists(sym_obj):
                    match = sym_obj

            label_side = get_label_side(guide)
            if not match and label_side == "R" and guide.startswith("R"):
                opposite_guide = change_label_side(guide)
                if opposite_guide:
                    sym_obj = "L" + opposite_guide[1:]
                    if cmds.objExists(sym_obj):
                        match = sym_obj

            # connect
            if match:
                for attr in attrs:
                    source = "{}.{}".format(match, attr)
                    destination = "{}.{}".format(guide, attr)
                    cmds.connectAttr(source, destination, force=True)

    def mirror_guides_in_module(
        self, guides, attrs=("translate", "rotate", "scale")
    ):
        """It goes right to left"""
        for guide in guides:
            match = None
            label_side = get_label_side(guide)
            opposite_guide = change_label_side(guide)
            if self.side == "M" and label_side == "R":
                sym_obj = "L" + guide[1:]
                if cmds.objExists(sym_obj):
                    match = sym_obj

            if not match and label_side == "R":
                sym_obj = opposite_guide
                if cmds.objExists(sym_obj):
                    match = sym_obj

            # connect
            if match:
                for attr in attrs:
                    source = "{}.{}".format(match, attr)
                    destination = "{}.{}".format(guide, attr)
                    cmds.connectAttr(source, destination, force=True)

    # skeleton rig ---
    def build_skeleton_rig(self):
        """Build the skeleton joints."""
        super(Module, self).build_skeleton_rig()
        self.bind_joints.clear()

        # reset guides on grid before build
        self.guide_connections = {}
        if self.side_bool:
            for attr in "trs":
                plug_target = self.guide_nodes["curves"][-1] + "." + attr
                plugs = cmds.listConnections(
                    plug_target, plugs=True, skipConversionNodes=True
                )
                if not plugs:
                    continue
                cmds.disconnectAttr(plugs[0], plug_target)
                self.guide_connections[plugs[0]] = plug_target

        guide = self.guide_nodes["curves"][-1]
        self.guides_matrix = cmds.xform(
            guide, query=True, matrix=True, worldSpace=True
        )
        reset_transforms(guide, ["translate", "rotate"])

        # build
        self.follow_joint_grp = cmds.createNode(
            "transform",
            name=self.name + "_follow_joints_grp",
            parent=self.rig_joints_grp,
            skipSelect=True,
        )

        self.build_driver_skeleton()
        self.build_mains_skeleton()
        self.build_fk_skeleton()
        if self.properties["collider_system"].value:
            self.build_colliders_skeleton()
        else:
            self.bind_joints["collider"] = []

    def build_driver_skeleton(self):
        # driver ---
        driver = create_joint_hierarchy_on_guides(
            base_name=self.name + "_driver",
            number=1,
            guides=[self.guide_nodes["curves"][1]],
            parent=self.follow_joint_grp,
        )[0]

        self.bind_joints["driver"] = driver

    def build_mains_skeleton(self):
        # mains ---
        mains = []
        for j, guide in enumerate(self.guide_nodes["main"]):
            radius = self.guide_data["main"]["radius"]
            raw = []
            for i in range(self.properties["main_controls_count"].value):
                base_name = "label{}_main_{}_{}_bind".format(
                    self.name[1:], j, i + 1
                )

                jnt = create_joint(
                    name=base_name, parent=self.rig_joints_grp, radius=radius
                )
                raw.append(jnt)
            pos = get_obj_position(guide)
            closest_uv = surface_util.point_to_parameter(
                self.guide_nodes["surface"], pos
            )
            place_by_distance_on_surface(
                raw, self.guide_nodes["surface"], closest_uv[0]
            )

            # rename by label
            if j == 0:
                # determine label compare to main 0 positions
                labels_data = get_objs_label(raw)
            for jnt, label in labels_data.items():
                split_jnt = jnt.split("_")
                split_jnt[-3] = str(j)
                actual_jnt = "_".join(split_jnt)
                nice_label = get_nice_label(label, self.side, force=True)
                if self.side_bool:
                    # invert side if module is R side
                    nice_label = change_label_side(nice_label)
                jnt_name = actual_jnt.replace("label", nice_label)
                jnt_parts = jnt_name.split("_")
                del jnt_parts[-2]
                name = "_".join(jnt_parts)
                new_jnt = cmds.rename(actual_jnt, name)

                mains.append(new_jnt)
        self.bind_joints["main"] = mains

    def build_fk_skeleton(self):
        # fk ---
        fk_chains = []
        for chains in self.guide_nodes["fk"]:
            label = chains[0].replace("_root_guideObject", "")

            # create base joint
            root_guide_radius = cmds.getAttr(chains[0] + ".radius")
            base_joint = None
            if self.properties["fk_starts_from_surface_base"].value:
                base_joint = create_joint(
                    label + "_root_bind",
                    parent=self.rig_joints_grp,
                    radius=root_guide_radius,
                )

                closest_uv = []
                for i, obj in enumerate([
                    self.guide_nodes["fk_base"],
                    chains[0],
                ]):
                    pos = get_obj_position(obj)
                    obj_closest_uv = surface_util.point_to_parameter(
                        self.guide_nodes["surface"], pos
                    )
                    closest_uv.append(obj_closest_uv[i])
                uv = closest_uv

                translates = surface_util.parameter_to_point(
                    self.guide_nodes["surface"], uv
                )
                rotates = surface_util.orient_on_surface(
                    self.guide_nodes["surface"], translates
                )
                rotates[0] -= 180  # make translate order XYZ
                cmds.xform(
                    base_joint,
                    translation=translates,
                    rotation=rotates,
                    worldSpace=True,
                )
                cmds.rotate(
                    -90,
                    base_joint,
                    rotateZ=True,
                    objectSpace=True,
                    relative=True,
                )

            # create mid main joints
            mid_joint = None
            fk_mid_chain = []
            if self.guide_data["main"]["count"] > 1:
                parent_mid = base_joint if base_joint else self.rig_joints_grp
                for i, loc_guide in enumerate(self.guide_nodes["main"][1::]):
                    mid_joint = create_joint(
                        "{}_mid_{}_bind".format(label, i),
                        parent=parent_mid,
                        radius=root_guide_radius,
                        match_to=None,
                        reset=False,
                    )
                    closest_uv = []
                    for j, obj in enumerate([loc_guide, chains[0]]):
                        pos = get_obj_position(obj)
                        obj_closest_uv = surface_util.point_to_parameter(
                            self.guide_nodes["surface"], pos
                        )
                        closest_uv.append(obj_closest_uv[j])
                    uv = closest_uv

                    translates = surface_util.parameter_to_point(
                        self.guide_nodes["surface"], uv
                    )

                    cmds.xform(
                        mid_joint, translation=translates, worldSpace=True
                    )
                    parent_mid = mid_joint
                    fk_mid_chain.append(mid_joint)

                    if not base_joint and i == 0:
                        continue
                    reset_transforms(mid_joint, ["rotate", "jointOrient"])

            # create fk chain
            number = self.properties["fk_controls_count"].value + 1
            parent = (
                mid_joint
                if mid_joint
                else (base_joint if base_joint else self.rig_joints_grp)
            )
            jnts = create_joint_hierarchy_on_guides(
                base_name=label,
                number=number,
                guides=chains,
                parent=parent,
                end_suffix="jnt",
            )
            jnts = fk_mid_chain + jnts
            if base_joint:
                jnts.insert(0, base_joint)

            fk_chains.append(jnts)
        self.bind_joints["fk"] = fk_chains

    def build_colliders_skeleton(self):
        # collider ---
        colliders_guide = self.guide_nodes["colliders"]
        intermediates_guide = [
            loc for loc in self.guide_nodes["locators"] if "inter" in loc
        ]
        guide_count = len(colliders_guide)
        skeleton_config = {}  # label -> sides rotates
        if guide_count > 1:
            skeleton_config["main"] = {"L": 0, "R": 0, "M": 0}
            skeleton_config["front"] = {"L": 0, "R": 0, "M": 0}
            skeleton_config["rear"] = {"L": 180, "R": -180, "M": 0}
            skeleton_config["mid"] = {"L": 90, "R": -90, "M": 0}
        else:
            skeleton_config["mainL"] = {"L": 0, "R": -180, "M": 0}
            skeleton_config["mainR"] = {"L": 0, "R": -180, "M": 0}
            skeleton_config["frontL"] = {"L": 0, "R": 0, "M": 0}
            skeleton_config["frontR"] = {"L": 0, "R": 0, "M": 0}
            skeleton_config["rearL"] = {"L": 180, "R": 180, "M": 0}
            skeleton_config["rearR"] = {"L": 180, "R": 180, "M": 0}
            skeleton_config["midL"] = {"L": 90, "R": 90, "M": 0}
            skeleton_config["midR"] = {"L": 90, "R": 90, "M": 0}
        for intermediate in intermediates_guide:
            skeleton_config[intermediate] = {"L": 0, "R": 0, "M": 0}
        skeleton_config["frontM"] = {"L": 0, "R": 0, "M": 0}
        skeleton_config["rearM"] = {"L": 0, "R": 0, "M": 180}

        # main group
        self.collider_grp = cmds.createNode(
            "transform",
            name=self.name + "_collider_joints_grp",
            parent=self.follow_joint_grp,
            skipSelect=True,
        )

        colliders = []
        for idx, guide_chain in enumerate(colliders_guide):
            guide_side = get_label_side(guide_chain[0])
            for key, rotates_data in skeleton_config.items():
                base_name = "{}_{}{}{}_collider".format(
                    self.side, key, guide_side, self.name[1:]
                )
                check = {
                    "mainL",
                    "frontL",
                    "rearL",
                    "midL",
                    "mainR",
                    "frontR",
                    "rearR",
                    "midR",
                }
                check_middle = {"frontM", "rearM"}
                if key in check or key in check_middle:
                    base_name = "{}_{}{}_collider".format(
                        self.side, key, self.name[1:]
                    )
                if "inter" in key:
                    key_label = key.split(self.name[1:])[0]
                    base_name = "{}{}_collider".format(
                        key_label, self.name[1:]
                    )
                base_name_side = get_label_side(base_name)
                if key in check_middle and guide_count > 1 and idx == 0:
                    # create middle only after all others
                    continue
                if (
                    self.side == "M"
                    and "inter" in key
                    and base_name_side != guide_side
                ):
                    # create inter only on good side
                    continue
                parent_name = base_name + "_offset"
                if cmds.objExists(parent_name):
                    # avoid double creation
                    continue
                parent = cmds.createNode(
                    "transform",
                    name=parent_name,
                    parent=self.collider_grp,
                    skipSelect=True,
                )

                # create chain
                jnts = create_joint_hierarchy_on_guides(
                    base_name=base_name,
                    number=3,
                    guides=guide_chain,
                    parent=parent,
                    index_only=False,
                    axis="Y",
                )
                reset_transforms(jnts[0])
                matrix_match_transforms(parent, guide_chain[0])

                # aim inter translateZ to guide
                if "inter" in key:
                    pos0 = get_obj_position(key)
                    pos1 = get_obj_position(parent)

                    vec = [pos0[0] - pos1[0], 0, pos0[2] - pos1[2]]
                    length = math.sqrt(vec[0] ** 2 + vec[2] ** 2)
                    vec_norm = [vec[0] / length, 0, vec[2] / length]
                    angle_rad = math.atan2(vec_norm[0], vec_norm[2])
                    angle_deg = math.degrees(angle_rad)
                    cmds.rotate(
                        angle_deg,
                        parent,
                        rotateY=True,
                        objectSpace=True,
                        relative=True,
                        forceOrderXYZ=True,
                    )

                # pos middle between guides
                if key in check_middle and self.side == "M":
                    for i in range(2):
                        key_sides = {key[:-1] + side for side in "LR"}
                        matches = [
                            chain[i]
                            for chain in colliders
                            if any(k in chain[i] for k in key_sides)
                            and "inter" not in chain[0]
                        ]
                        target = parent if i == 0 else jnts[i]
                        apply_matrix(target, self.guides_matrix)
                        reset_transforms(target, ["scale"])
                        for axis in "xyz":
                            rvalue = -cmds.getAttr(
                                "{}.r{}".format(target, axis)
                            )
                            cmds.setAttr("{}.r{}".format(target, axis), rvalue)
                        xform_average_match_transforms(
                            target, matches, ["translation"]
                        )

                # reorient chain
                cmds.rotate(
                    rotates_data[base_name_side],
                    parent,
                    rotateY=True,
                    objectSpace=True,
                    relative=True,
                )

                colliders.append(jnts)
        self.bind_joints["collider"] = colliders

    # animation rig ---
    def build_anim_rig(self):
        """Build the main animation rig."""
        super(Module, self).build_anim_rig()
        self.anim_ctrls.clear()

        self.follow_ctrl_grp = cmds.createNode(
            "transform",
            name=self.name + "_follow_ctrls_grp",
            parent=self.rig_ctrls_grp,
            skipSelect=True,
        )

        self.build_driver_anim_rig()
        self.build_surface_anim_rig()
        self.build_main_controls_anim_rig()
        self.build_fk_controls_anim_rig()
        if self.properties["collider_system"].value:
            self.build_collider_anim_rig()

        # input / output module
        driver_zero = cmds.listRelatives(
            self.anim_ctrls["driver"], parent=True
        )[0]
        self.add_input("main", driver_zero)
        self.connect_skeleton_rig()

    def build_driver_anim_rig(self):
        # driver ---
        ctrl_name = self.name + "_driver"
        ctrl = rig.control.Control(
            name=ctrl_name,
            shape_type="circle",
            color=self.properties["main_control_color"].value,
            priority=1,
            offset_ctrl=False,
        )
        ctrl.parent = self.rig_ctrls_grp
        ctrl.snap_to(self.guide_nodes["curves"][-1])
        ctrl.scale(3.0, 3.0, 3.0)
        driver = str(ctrl)

        self.anim_ctrls["driver"] = driver

        # connect driver
        self.hook_misc_grp = cmds.createNode(
            "transform",
            name=self.name + "_hook_misc_grp",
            parent=self.rig_misc_grp,
            skipSelect=True,
        )
        constraint_util.constraint_nodes({driver: [self.follow_joint_grp]})
        constraint_util.constraint_nodes({driver: [self.hook_misc_grp]})
        constraint_util.constraint_nodes(
            {driver: [self.follow_ctrl_grp]}, parent=False
        )

    def build_surface_anim_rig(self):
        # surface ---
        surfaces = []
        for label, cvs_count in zip(
            ["surface", "rig_surface"],
            [self.cvs_count, self.cvs_count_colliders],
        ):
            curves = []
            for i, data in enumerate(self.guide_data["curve"]):
                crv = create_circle_curve(
                    name="{}_crv_{}_tmp".format(self.name, i),
                    cvs_count=cvs_count,
                    radius=data["radius"],
                    reverse=self.side_bool,
                )
                curves.append(crv)
                matrix_match_transforms(crv, self.guide_nodes["curves"][i])

            surf_name = self.guide_nodes["surface"].replace(
                "surf_guideObject", label
            )
            surface = cmds.loft(
                curves[::-1],
                name=surf_name,
                sectionSpans=self.properties["surface_section_spans"].value,
                constructionHistory=False,
            )[0]
            cmds.delete(curves)

            cmds.parent(surface, self.rig_misc_grp)
            surfaces.append(surface)

        # attach surfaces
        name = surfaces[0] + "_proximityWrap"
        create_proximity_wrap_on_surface([surfaces[-1]], [surfaces[0]], name)

        self.anim_ctrls["surface"] = surfaces

    def build_main_controls_anim_rig(self):
        # main ---
        mains = []
        for jnt in self.bind_joints["main"]:
            ctrl_name = "_".join(jnt.split("_")[:-1])
            ctrl = rig.control.Control(
                name=ctrl_name,
                shape_type="sphere",
                color=self.properties["main_control_color"].value,
                priority=1,
                offset_ctrl=False,
            )
            ctrl.parent = self.rig_ctrls_grp
            ctrl.snap_to(jnt)
            ctrl.scale(0.2, 0.2, 0.2)

            # attach on surf
            pos = get_obj_position(str(ctrl))
            closest_uv = surface_util.point_to_parameter(
                self.anim_ctrls["surface"][-1], pos
            )
            create_hook_on_surface(
                self.anim_ctrls["surface"][-1],
                closest_uv,
                str(ctrl.zero),
                reset=False,
                attrs=["translate", "rotate"],
                inherits_transform=True,
                relative=False,
            )

            mains.append(str(ctrl))

        # hierarchy mains
        mains_dict = {}
        for ctrl in mains:
            match = re.match(r"(.+?)_\d+_ctrl$", ctrl)
            base = match.group(1) if match else ctrl
            mains_dict.setdefault(base, []).append(ctrl)
        hierarchies = list(mains_dict.values())

        for hierarchy in hierarchies:
            for i in range(1, len(hierarchy)):
                ctrl = hierarchy[i]
                ctrl_parent = hierarchy[i - 1]
                hook_parent = ctrl_parent + "_surf_hook_grp"
                ctrl_surf_mx_parent = ctrl_parent + "_surf_mx"
                ctrl_surf_mx = ctrl + "_surf_mx"
                ctrl_surf_dmx = ctrl + "_surf_dmx"

                mmx = cmds.createNode(
                    "multMatrix", name=ctrl + "_mmx", skipSelect=True
                )
                mmx_parent = cmds.createNode(
                    "multMatrix", name=ctrl_parent + "_mmx", skipSelect=True
                )
                ivmmx = cmds.createNode(
                    "inverseMatrix",
                    name=ctrl_parent + "_ivmmx",
                    skipSelect=True,
                )
                pkmmx = cmds.createNode(
                    "pickMatrix",
                    name=ctrl_parent + "_pkmmx",
                    skipSelect=True,
                )
                cmds.setAttr(pkmmx + ".useScale", 0, lock=True)
                cmds.setAttr(pkmmx + ".useShear", 0, lock=True)
                offset = constraint_util.mtx_offset(
                    source=hook_parent, target=ctrl_parent
                )
                cmds.setAttr(
                    mmx_parent + ".matrixIn[0]", offset, type="matrix"
                )

                cmds.connectAttr(
                    ctrl_surf_mx + ".matrixSum", mmx + ".matrixIn[0]"
                )
                cmds.connectAttr(
                    ctrl_surf_mx_parent + ".matrixSum",
                    mmx_parent + ".matrixIn[1]",
                )
                cmds.connectAttr(
                    mmx_parent + ".matrixSum", ivmmx + ".inputMatrix"
                )
                cmds.connectAttr(ivmmx + ".outputMatrix", mmx + ".matrixIn[1]")
                cmds.connectAttr(
                    ctrl_parent + ".worldMatrix[0]", pkmmx + ".inputMatrix"
                )
                cmds.connectAttr(pkmmx + ".outputMatrix", mmx + ".matrixIn[2]")
                cmds.connectAttr(
                    mmx + ".matrixSum",
                    ctrl_surf_dmx + ".inputMatrix",
                    force=True,
                )

        self.anim_ctrls["main"] = mains

    def build_fk_controls_anim_rig(self):
        # fk ---
        fk = []
        for chain in self.bind_joints["fk"]:
            parent = self.follow_ctrl_grp
            ctrls = []
            for i, jnt in enumerate(chain[:-1]):
                ctrl_name = "_".join(jnt.split("_")[:-1])
                ctrl = rig.control.Control(
                    name=ctrl_name,
                    shape_type="square",
                    color=self.properties["fk_control_color"].value,
                    priority=0,
                    offset_ctrl=False,
                )
                ctrl.parent = parent
                ctrl.scale(0.15, 0.15, 0.15)
                matrix_match_transforms(str(ctrl.zero), jnt)

                parent = str(ctrl)  # change parent on next loop
                ctrls.append(str(ctrl))

                if "fk_root_" in jnt or "fk_mid_" in jnt:
                    # hide controls
                    shape = cmds.listRelatives(str(ctrl), shapes=True)[0]
                    cmds.setAttr(shape + ".lodVisibility", 0)

                # attach fk chain on surface
                if i == 0 or "fk_mid_" in jnt:
                    hook_attrs = ["translate", "rotate"]
                    surf_attrs = [
                        "position",
                        "normalizedNormal",
                        "normalizedTangentU",
                        "normalizedTangentV",
                    ]
                    source = None
                    fk_count = self.properties["fk_controls_count"].value
                    add = 1 if len(chain) == fk_count + 1 else 2
                    if i + add == len(chain) - fk_count:
                        source = cmds.createNode(
                            "transform",
                            name=chain[-1] + "_source",
                            parent=self.hook_misc_grp,
                            skipSelect=True,
                        )
                        matrix_match_transforms(source, chain[-1])

                    for obj in [source, str(ctrl)]:
                        if obj is None:
                            continue
                        if source and obj == str(ctrl):
                            # their will be the aim on it
                            hook_attrs = ["translate"]
                            surf_attrs = ["position"]
                        child = cmds.listRelatives(obj, parent=True)[0]
                        if obj == source:
                            child = source
                        pos = get_obj_position(obj)
                        closest_uv = surface_util.point_to_parameter(
                            self.anim_ctrls["surface"][0], pos
                        )
                        if (
                            obj == source
                            and self.properties[
                                "fk_aims_from_surface_end"
                            ].value
                        ):
                            closest_uv = [1, closest_uv[1]]
                        hook = create_hook_on_surface(
                            surface=self.anim_ctrls["surface"][0],
                            uvs=closest_uv,
                            child=child,
                            reset=False,
                            attrs=hook_attrs,
                            surf_attrs=surf_attrs,
                            inherits_transform=True,
                            relative=False,
                        )
                    if source:
                        cmds.aimConstraint(
                            source,
                            hook,
                            worldUpType="objectrotation",
                            worldUpObject=source,
                        )
            if ctrls:
                sets = [
                    ctrl
                    for ctrl in ctrls
                    if "fk_root_" not in ctrl and "fk_mid_" not in ctrl
                ]
                # create controls set selection
                ctrl_label = "_".join(ctrls[0].split("_")[:-2])
                rig_sets.create_ctrl_selection_set(ctrl_label + "_chain", sets)

                fk.append(ctrls)
        self.anim_ctrls["fk"] = fk

    def build_collider_anim_rig(self):
        # locators ---
        # root locators
        self.root_locs = []
        for i in [0, -1]:
            chain = self.guide_nodes["colliders"][i]
            main = chain[0]
            base_name = main.replace("guideObject", "")
            if self.side != "M":
                sides = "LR"
                base_side = get_label_side(base_name)
                base_name = base_name.replace(
                    self.name[1:] + base_side, self.name[1:] + sides[i]
                )
            loc = create_locator(
                name=base_name + "loc",
                parent=self.hook_misc_grp,
                reset=False,
                match_to=main,
                color="dark_red",
                scale=1.5,
            )
            self.root_locs.append(loc)
            self.anim_ctrls.setdefault("locator", []).append(loc)

        # end locators
        for guide in self.guide_nodes["locators"]:
            parent = self.root_locs[0]
            if len(self.root_locs) > 1:
                guide_side = get_label_side(guide)
                for root in self.root_locs:
                    root_side = get_label_side(root)
                    if root_side == guide_side:
                        parent = root
                        break

            base_name = guide.replace("guideObject", "")
            loc = create_locator(
                name=base_name + "end_loc",
                parent=parent,
                reset=False,
                match_to=guide,
                color="dark_red",
                scale=1.5,
            )
            self.anim_ctrls.setdefault("locator", []).append(loc)

    # connect ---
    def connect_skeleton_rig(self):
        self.connect_main_skeleton_rig()
        self.connect_fk_skeleton_rig()
        if self.properties["collider_system"].value:
            self.connect_colliders_skeleton_rig()

        # reapply initial pos
        driver_offset = add_offset(self.anim_ctrls["driver"])
        to_pos = self.anim_ctrls["surface"] + [driver_offset]
        for obj in to_pos:
            apply_matrix(obj, self.guides_matrix)
            reset_transforms(obj, ["scale"])
            if (
                self.side_bool
                and self.properties["mirror"].value
                and obj != to_pos[-1]
            ):
                for attr in [".s" + y for y in "xz"]:
                    cmds.setAttr(obj + attr, -1)
        if self.side_bool and self.properties["mirror"].value:
            value = cmds.getAttr(self.guide_nodes["curves"][-1] + ".sx")
            cmds.setAttr(self.guide_nodes["curves"][-1] + ".sx", -value)

        # continue to connect
        self.connect_surface_rig()

        # reapply initial guides pos
        apply_matrix(self.guide_nodes["curves"][-1], self.guides_matrix)
        for source, target in self.guide_connections.items():
            cmds.connectAttr(source, target)

    def connect_main_skeleton_rig(self):
        # main ---
        ctrls_main = self.anim_ctrls["main"]
        jnts_main = self.bind_joints["main"]
        for ctrl, jnt in zip(ctrls_main, jnts_main):
            constraint_util.mtx_parent_constraint(
                ctrl, jnt, skip_scale="xyz", maintain_offset=False
            )
            output = cmds.listConnections(ctrl + ".worldMatrix[0]")
            ctrl_ppmx = ctrl + "_pkmmx"
            if not cmds.objExists(ctrl_ppmx):
                ctrl_ppmx = cmds.createNode(
                    "pickMatrix", name=ctrl_ppmx, skipSelect=True
                )
                cmds.connectAttr(
                    ctrl + ".worldMatrix[0]", ctrl_ppmx + ".inputMatrix"
                )
                cmds.setAttr(ctrl_ppmx + ".useScale", 0, lock=True)
                cmds.setAttr(ctrl_ppmx + ".useShear", 0, lock=True)

            cmds.connectAttr(
                ctrl_ppmx + ".outputMatrix",
                output[0] + ".matrixIn[1]",
                force=True,
            )

            for axis in "XYZ":
                cmds.connectAttr(
                    self.rig_grp + ".inputScale",
                    ctrl + "_surf_hook_grp.scale" + axis,
                    force=True,
                )

    def connect_surface_rig(self):
        # bind surfaces ---
        # bind main surface
        surface_main = self.anim_ctrls["surface"][0]
        binds = self.bind_joints["main"]
        skin_name = surface_main + "_skinCluster"
        cmds.skinCluster(
            surface_main,
            binds,
            name=skin_name,
            maximumInfluences=1,
            weightDistribution=1,
            dropoffRate=0.4,
            toSelectedBones=True,
        )[0]
        # invert bind prematrice
        for jnt in binds:
            dest_plug = cmds.listConnections(
                jnt + ".worldMatrix[0]", plugs=True
            )[0]
            target_plug = dest_plug.replace(".matrix", ".bindPreMatrix")
            source = jnt.replace("bind", "ctrl_surf_pkmmx")
            mmx = cmds.createNode(
                "multMatrix", name=source + "_off_mmx", skipSelect=True
            )
            ivmmx = cmds.createNode(
                "inverseMatrix", name=source + "_ivmmx", skipSelect=True
            )
            offset = constraint_util.mtx_offset(
                source_mtx=cmds.getAttr(source + ".outputMatrix"),
                target=jnt.replace("bind", "ctrl"),
            )
            cmds.setAttr(mmx + ".matrixIn[0]", offset, type="matrix")
            cmds.connectAttr(source + ".outputMatrix", mmx + ".matrixIn[1]")
            cmds.connectAttr(mmx + ".matrixSum", ivmmx + ".inputMatrix")
            cmds.connectAttr(ivmmx + ".outputMatrix", target_plug)

        # bind second surface
        bind_collider_end = [jnt[-1] for jnt in self.bind_joints["collider"]]
        binds = bind_collider_end
        surface_collider = self.anim_ctrls["surface"][-1]
        skin_name = surface_collider + "_skinCluster"
        skin_cluster = cmds.skinCluster(
            surface_collider,
            self.bind_joints["driver"],
            name=skin_name,
            skinMethod=1,
            maximumInfluences=1,
            toSelectedBones=True,
        )[0]
        if not self.properties["collider_system"].value:
            # only bind to driver joint if not collider system
            return

        for bind in binds:
            cmds.skinCluster(
                skin_cluster, edit=True, addInfluence=bind, weight=0
            )

        # edit weights by label
        first_cv_loop = cmds.ls(
            self.guide_nodes["surface"] + ".cv[0][*]", flatten=True
        )
        cvs_label_data = get_objs_label(first_cv_loop)
        for cv, label in cvs_label_data.items():
            match = None
            nice_label = get_nice_label(label, self.side, force=True)
            for bind in binds:
                match0 = label + self.name[1:]
                match1 = nice_label + self.name[1:]
                if match0 in bind or match1 in bind:
                    match = bind
                    break
            if not match:
                continue

            # skinning cvs u line to match joint
            cv_numbers = re.findall(r"\[(\d+)\]", cv)
            v = int(cv_numbers[1])
            for u in range(self.properties["surface_section_spans"].value + 3):
                # skip first and second cvs loop (keep assigned to driver)
                point = "{}.cv[{}][{}]".format(surface_collider, u + 2, v)
                cmds.skinPercent(
                    skin_cluster,
                    point,
                    transformValue=[(match, 1.0)],
                    normalize=True,
                )

    def connect_fk_skeleton_rig(self):
        # fk ---
        ctrls_fk = self.anim_ctrls["fk"]
        jnts_fk = self.bind_joints["fk"]
        fl = cmds.createNode("floatMath", name=self.rig_grp + "_fl")
        cmds.connectAttr(self.rig_grp + ".inputScale", fl + ".floatA")
        cmds.setAttr(fl + ".floatB", -1, lock=True)
        for ctrls, jnts in zip(ctrls_fk, jnts_fk):
            for ctrl, jnt in zip(ctrls, jnts):
                reset_transforms(jnt, ["scale"])
                if ctrl != ctrls[-self.properties["fk_controls_count"].value]:
                    reset_transforms(
                        cmds.listRelatives(ctrl, parent=True)[0], ["scale"]
                    )
                constraint_util.mtx_parent_constraint(
                    ctrl, jnt, skip_scale="xyz"
                )

                pma = cmds.createNode("plusMinusAverage", name=jnt + "_pma")
                for axis in "xyz":
                    cmds.connectAttr(
                        ctrl + ".s" + axis,
                        pma + ".input3D[0].input3D" + axis,
                    )
                    cmds.connectAttr(
                        fl + ".outFloat",
                        pma + ".input3D[1].input3D" + axis,
                    )
                    cmds.connectAttr(
                        pma + ".output3D" + axis, jnt + ".s" + axis
                    )

    def connect_colliders_skeleton_rig(self):
        # vector setup ---
        if self.properties["collider_system"].value:
            self.organize_colliders_list()
            self.connect_default_colliders()
            self.connect_middle_colliders()
            self.connect_interactions_between_colliders()

    def organize_colliders_list(self):
        def categorize(label):
            categories = []
            label_side = get_label_side(label)
            if "main" in label:
                categories.append("main")
            elif label_side != "M":
                categories.append("rest")
            if "front" in label and "inter" not in label and label_side != "M":
                categories.append("front")
            if "rear" in label and "inter" not in label and label_side != "M":
                categories.append("rear")
            if "mid" in label and "inter" not in label and label_side != "M":
                categories.append("mid")
            if "inter" in label:
                categories.append("inter")
            if label_side == "L" and "main" not in label:
                categories.append("left")
            if label_side == "R" and "main" not in label:
                categories.append("right")
            if label_side == "M" and "main" not in label:
                categories.append("middle")

            return categories

        def add_to_dict(d, key, value):
            d.setdefault(key, []).append(value)

        self.colliders_list = {}
        self.locators_list = {}

        colliders_all = self.bind_joints["collider"]
        locators_all = self.anim_ctrls["locator"]
        max_len = max(len(colliders_all), len(locators_all))

        for i in range(max_len):
            chain = colliders_all[i] if i < len(colliders_all) else []
            loc = locators_all[i] if i < len(locators_all) else []

            if chain:
                add_to_dict(self.colliders_list, "all", chain)
                for category in categorize(chain[0]):
                    add_to_dict(self.colliders_list, category, chain)
            if loc:
                add_to_dict(self.locators_list, "all", loc)
                for category in categorize(loc):
                    add_to_dict(self.locators_list, category, loc)

    def connect_default_colliders(self):
        self.default_data = {}
        for collider in self.colliders_list["all"]:
            # connect mid rot collider chain
            if "main" in collider[0]:
                continue
            float_math = cmds.createNode(
                "floatMath",
                name="{}_X_floatMath".format(collider[1]),
                skipSelect=True,
            )
            cmds.setAttr(float_math + ".operation", 2)
            cmds.connectAttr(collider[0] + ".rotateX", float_math + ".floatA")
            cmds.connectAttr(
                float_math + ".outFloat", collider[1] + ".rotateX"
            )
            self.default_data[collider[1]] = {
                "out_plug": float_math + ".floatB",
                "remap": None,
                "vector_prdt": None,
            }

        for i in [0, -1]:
            chain = self.colliders_list["main"][i]
            # main vector
            name_pma = "_".join(chain[0].split("_")[:-2])
            main_pma = cmds.createNode(
                "plusMinusAverage", name=name_pma, skipSelect=True
            )
            cmds.setAttr(main_pma + ".operation", 2)

            self.default_data[chain[0]] = {
                "out_plug": main_pma + ".output3D",
                "remap": None,
                "vector_prdt": None,
            }
            for j in [0, -1]:
                jnt = chain[j]
                name_dmx = jnt + "_decomposeMatrix"
                decompose_matrix = cmds.createNode(
                    "decomposeMatrix", name=name_dmx, skipSelect=True
                )
                # connections
                cmds.connectAttr(
                    jnt + ".worldMatrix[0]", decompose_matrix + ".inputMatrix"
                )
                cmds.connectAttr(
                    decompose_matrix + ".outputTranslate",
                    "{}.input3D[{}]".format(main_pma, j * -1),
                )

        # build vector setup
        for i, loc_root in enumerate(self.root_locs):
            side_config = {"L": "left", "R": "right", "M": "rest"}
            loc_root_side = get_label_side(loc_root)
            loc_ends = self.locators_list[side_config[loc_root_side]]
            colliders = self.colliders_list[side_config[loc_root_side]]
            for chain in colliders:
                match_main = self.colliders_list["main"][i][0]
                match_end = None
                for loc in loc_ends:
                    nice_name = get_nice_label(loc, self.side, force=True)
                    nice_name_bind = nice_name.replace("loc", "bind")
                    loc_bind = loc.replace("loc", "bind")
                    if chain[-1] not in {loc_bind, nice_name_bind}:
                        continue
                    match_end = loc
                    break
                if not match_end:
                    continue

                remap, vector_product = build_collider_vector_setup(
                    locator_root=loc_root,
                    locator_end=match_end,
                    main_vector_plug=self.default_data[match_main]["out_plug"],
                    target_plug=chain[0] + ".rx",
                )
                for item in [chain[0], match_end]:
                    self.default_data[item] = {
                        "out_plug": remap + ".outValue",
                        "remap": remap,
                        "vector_prdt": vector_product,
                    }

                # user attributes
                vector_value = cmds.getAttr(remap + ".inputValue")
                ctrl = self.anim_ctrls["driver"]
                name = match_end.replace(
                    "{}_collider_end_loc".format(self.name[1:]), ""
                )[2:]
                name = name.replace(get_label_side(match_end), "")
                float_plug = self.default_data[chain[1]]["out_plug"]
                if i == 0:
                    attr_base_name = name
                    add_custom_attr(
                        ctrl,
                        name,
                        "enum",
                        nice_name=name.upper() + "             ",
                        enum_names=["----------"],
                        keyable=False,
                        lock=True,
                    )
                    start = add_custom_attr(
                        ctrl,
                        name + "_start",
                        "double",
                        nice_name="Start",
                        default=vector_value + 0.3,
                        min=-1,
                        max=1,
                        keyable=False,
                    )
                    end = add_custom_attr(
                        ctrl,
                        name + "_max",
                        "double",
                        nice_name="Max",
                        default=-60.0,
                        keyable=False,
                    )
                    bend = add_custom_attr(
                        ctrl,
                        name + "_bend",
                        "double",
                        nice_name="Bend",
                        default=0.5,
                        keyable=False,
                    )
                    interp_1 = add_custom_attr(
                        ctrl,
                        name + "_interpolation_25",
                        "double",
                        nice_name="Interp 0.25",
                        default=0.25,
                        min=0,
                        max=1,
                        keyable=False,
                    )
                    interp_2 = add_custom_attr(
                        ctrl,
                        name + "_interpolation_50",
                        "double",
                        nice_name="Interp 0.50",
                        default=0.5,
                        min=0,
                        max=1,
                        keyable=False,
                    )
                    interp_3 = add_custom_attr(
                        ctrl,
                        name + "_interpolation_75",
                        "double",
                        nice_name="Interp 0.75",
                        default=0.75,
                        min=0,
                        max=1,
                        keyable=False,
                    )
                connections_config = {
                    "{}.{}".format(
                        ctrl, start.replace(attr_base_name, name)
                    ): remap + ".inputMin",
                    "{}.{}".format(
                        ctrl, end.replace(attr_base_name, name)
                    ): remap + ".outputMax",
                    "{}.{}".format(
                        ctrl, bend.replace(attr_base_name, name)
                    ): float_plug,
                    "{}.{}".format(
                        ctrl, interp_1.replace(attr_base_name, name)
                    ): remap + ".value[2].value_FloatValue",
                    "{}.{}".format(
                        ctrl, interp_2.replace(attr_base_name, name)
                    ): remap + ".value[3].value_FloatValue",
                    "{}.{}".format(
                        ctrl, interp_3.replace(attr_base_name, name)
                    ): remap + ".value[4].value_FloatValue",
                }
                for source, target in connections_config.items():
                    cmds.connectAttr(source, target)

    def connect_middle_colliders(self):
        colliders_middle = self.colliders_list["middle"]
        for chain in colliders_middle:
            label = chain[0].replace("_root_bind", "")
            direction = "front"
            if "rear" in chain[0]:
                direction = "rear"
            match_locs = self.locators_list[direction]
            match_colliders = self.colliders_list[direction]

            # create nodes
            condition = cmds.createNode(
                "condition", name=label + "_condition", skipSelect=True
            )
            blend_colors = cmds.createNode(
                "blendColors", name=label + "_blendColors", skipSelect=True
            )
            average = cmds.createNode(
                "average", name=label + "_average", skipSelect=True
            )
            negate = cmds.createNode(
                "negate", name=label + "_negate", skipSelect=True
            )

            # set attributes
            cmds.setAttr(condition + ".operation", 5)
            cmds.setAttr(condition + ".colorIfTrueR", 0.2)
            cmds.setAttr(condition + ".colorIfTrueG", 0.8)
            cmds.setAttr(condition + ".colorIfFalseR", 0.8)
            cmds.setAttr(condition + ".colorIfFalseG", 0.2)

            for i, (loc, jnts) in enumerate(zip(match_locs, match_colliders)):
                # len is always 2
                mult_matrix = cmds.createNode(
                    "multMatrix", name=label + "_multMatrix", skipSelect=True
                )
                dmx = cmds.createNode(
                    "decomposeMatrix",
                    name=label + "_decomposeMatrix",
                    skipSelect=True,
                )

                vector_prdt = self.default_data[loc]["vector_prdt"]

                # make connections
                count = "first" if i == 0 else "second"
                connections_config = {
                    jnts[0] + ".worldMatrix[0]": mult_matrix + ".matrixIn[0]",
                    jnts[0] + ".parentInverseMatrix[0]": mult_matrix
                    + ".matrixIn[1]",
                    mult_matrix + ".matrixSum": dmx + ".inputMatrix",
                    dmx + ".outputRotateX": "{}.color{}R".format(
                        blend_colors, i + 1
                    ),
                    dmx + ".outputRotateY": "{}.color{}G".format(
                        blend_colors, i + 1
                    ),
                    jnts[0] + ".rotateZ": average + ".input[{}]".format(i),
                    vector_prdt + ".outputX": condition
                    + ".{}Term".format(count),
                }
                if i == 1:
                    connections_config[jnts[0] + ".rotateZ"] = (
                        negate + ".input"
                    )
                    connections_config[negate + ".output"] = (
                        average + ".input[{}]".format(i)
                    )
                for source, target in connections_config.items():
                    cmds.connectAttr(source, target)

            # final connections
            connections_config = {
                condition + ".outColorR": blend_colors + ".blender",
                blend_colors + ".outputR": chain[0] + ".rotateX",
                blend_colors + ".outputG": chain[0] + ".rotateY",
                average + ".output": chain[0] + ".rotateZ",
                "{}.{}_bend".format(
                    self.anim_ctrls["driver"], direction
                ): self.default_data[chain[1]]["out_plug"],
            }
            for source, target in connections_config.items():
                cmds.connectAttr(source, target)

    def connect_interactions_between_colliders(self):
        for chain in self.colliders_list["mid"]:
            # mid collider drive other colliders rz * 0.5
            side_config = {"L": "left", "R": "right"}
            root = chain[0]
            root_side = get_label_side(root)
            colliders = self.colliders_list[side_config[root_side]]
            for jnts in colliders:
                jnt = jnts[0]
                if jnt == root:
                    continue
                plug = self.default_data[root]["out_plug"]
                float_math = cmds.createNode(
                    "floatMath", name=jnt + "_floatMath", skipSelect=True
                )
                cmds.connectAttr(plug, float_math + ".floatA")
                cmds.connectAttr(float_math + ".outFloat", jnt + ".rz")
                value = 0.5
                if "front" in jnt:
                    value = -0.5
                if "inter" in jnt:
                    value = value / 2.5
                cmds.setAttr(float_math + ".floatB", value)
                cmds.setAttr(float_math + ".operation", 2)

    def connect_input_spaces(
        self, label, drivers_data, orient_only=False, default_space_idx=0
    ):
        if self.properties["collider_system"].value and label != "main":
            side = label[0]
            parent = list(drivers_data.values())[0]
            chain = None
            for each in self.colliders_list["main"]:
                chain_side = get_label_side(each[0])
                if chain_side == side:
                    chain = each

            if all([parent, chain]) and cmds.objExists(parent):
                constraint_util.mtx_parent_constraint(
                    parent, chain[0], maintain_offset=True
                )

        else:
            super(Module, self).connect_input_spaces(
                label,
                drivers_data,
                orient_only=orient_only,
                default_space_idx=default_space_idx,
            )


def get_obj_position(obj):
    return cmds.xform(obj, query=True, translation=True, worldSpace=True)


def get_obj_side(obj, axis="X"):
    translates = get_obj_position(obj)
    axis_idx = {"X": 0, "Y": 1, "Z": 2}[axis.upper()]
    side = "M"
    if translates[axis_idx] > 0.0001:
        side = "L"
    elif translates[axis_idx] < -0.0001:
        side = "R"

    return side


def get_obj_direction(obj, axis="Z"):
    translates = get_obj_position(obj)
    axis_idx = {"X": 0, "Y": 1, "Z": 2}[axis.upper()]
    direction = "mid"
    if translates[axis_idx] > 0.0001:
        direction = "front"
    elif translates[axis_idx] < -0.0001:
        direction = "rear"

    return direction


def get_objs_label(objs, side_axis="X", direction_axis="Z"):
    data = {}
    position_data = {obj: get_obj_position(obj) for obj in objs}
    axis_idx = {"X": 0, "Y": 1, "Z": 2}[direction_axis.upper()]
    for obj in objs:
        side = get_obj_side(obj, side_axis)
        direction = get_obj_direction(obj, direction_axis)
        label = "{}_{}".format(side, direction)
        data[obj] = label

    # avoid clashing label
    label_to_objs = {}
    for obj, label in data.items():
        label_to_objs.setdefault(label, []).append(obj)

    for label, objects in label_to_objs.items():
        if len(objects) == 1:
            continue

        sorted_objs = sorted(
            objects,
            key=lambda obj: position_data[obj][axis_idx],
        )
        if "front" in label:
            sorted_objs = sorted_objs[::-1]

        for i, obj in enumerate(sorted_objs[1:]):
            new_label = "{}_inter_{}".format(label, i)
            data[obj] = new_label

    return data


def get_nice_label(label, module_side, force=False):
    nice_label = label  # e.g L_rear
    if module_side != "M" or force:
        split = label.split("_")
        nice_label = module_side + label[1:] + label[0]  # e.g L_rearL

        if len(split) >= 3:
            nice_label = module_side + insert_label_side(label, label[0])[1:]
            # e.g L_rearL_inter_0

    return nice_label


def get_label_side(label):
    label_side = label[0]
    split = label.split("_")
    target = split[1][-1]  # e.g L_rearR_inter_0_... target = R
    if target in SIDES:
        label_side = target

    return label_side


def add_offset(obj, suffix="offset", remove_obj_suffix=True):
    obj_parent = cmds.listRelatives(obj, parent=True)[0]
    matrix = cmds.xform(obj, query=True, matrix=True, worldSpace=True)

    obj_split = obj
    if remove_obj_suffix:
        obj_split = "_".join(obj.split("_")[:-1])
    name = obj_split + "_" + suffix
    offset = cmds.createNode(
        "transform", name=name, parent=obj_parent, skipSelect=True
    )
    cmds.parent(obj, offset)
    reset_transforms(obj)
    apply_matrix(offset, matrix)

    return offset


def add_custom_attr(obj, attr_name, attr_type, **kwargs):
    """Add attribute to an obj

    Args:
        obj (str): The object node
        attr_name (str): attribute long name
        attr_type (str): attribute type
            Can be: bool, enum, float, double, long, string
        **kwargs: Can be: default, keyable, min, max, nice_name, enum_names,
            hidden, lock, channel_box, string

    """
    # Common optional parameters
    default = kwargs.get("default")
    keyable = kwargs.get("keyable")
    min_val = kwargs.get("min")
    max_val = kwargs.get("max")
    nice_name = kwargs.get("nice_name")
    enum_names = kwargs.get("enum_names")
    hidden = kwargs.get("hidden")
    lock = kwargs.get("lock")
    channel_box = kwargs.get("channel_box")
    string = kwargs.get("string")

    default_value = default if default is not None else 0
    if keyable is None:
        keyable = True
    if hidden is None:
        hidden = False
    if channel_box is None:
        channel_box = True

    attr_flags = {}
    attr_flags["keyable"] = keyable
    attr_flags["hidden"] = hidden
    if nice_name:
        attr_flags["niceName"] = nice_name
    if default_value:
        attr_flags["defaultValue"] = default_value

    float_flags = {}
    if min_val is not None:
        float_flags["min"] = min_val
    if max_val is not None:
        float_flags["max"] = max_val

    set_flags = {}
    set_flags["channelBox"] = channel_box
    if lock:
        set_flags["lock"] = lock

    if attr_type == "bool":
        cmds.addAttr(
            obj, longName=attr_name, attributeType=attr_type, **attr_flags
        )

    elif attr_type == "enum":
        if not enum_names:
            return
        enum_str = ":".join(enum_names)
        cmds.addAttr(
            obj,
            longName=attr_name,
            attributeType=attr_type,
            enumName=enum_str,
            **attr_flags,
        )

    elif attr_type in {"float", "double", "long"}:
        cmds.addAttr(
            obj,
            longName=attr_name,
            attributeType=attr_type,
            **attr_flags,
            **float_flags,
        )

    elif attr_type == "string":
        cmds.addAttr(obj, longName=attr_name, dataType=attr_type, **attr_flags)
        if string:
            cmds.setAttr(f"{obj}.{attr_name}", string, type=attr_type)

    cmds.setAttr(f"{obj}.{attr_name}", **set_flags)
    cmds.setAttr(f"{obj}.{attr_name}", keyable=keyable)

    return attr_name


def build_collider_vector_setup(
    locator_root, locator_end, main_vector_plug, target_plug
):
    base_name = "_".join(locator_end.split("_")[:-2])

    # nodes
    plus_minus = cmds.createNode(
        "plusMinusAverage",
        name=base_name + "_plusMinusAverage",
        skipSelect=True,
    )
    vector_product = cmds.createNode(
        "vectorProduct", name=base_name + "_vectorProduct", skipSelect=True
    )
    remap = cmds.createNode(
        "remapValue", name=base_name + "_remapValue", skipSelect=True
    )

    # connections and set attributes
    connections_config = {
        # source plug -> target plug
        locator_root + ".worldPosition[0]": plus_minus + ".input3D[0]",
        locator_end + ".worldPosition[0]": plus_minus + ".input3D[1]",
        main_vector_plug: vector_product + ".input1",
        plus_minus + ".output3D": vector_product + ".input2",
        vector_product + ".outputX": remap + ".inputValue",
        remap + ".outValue": target_plug,
    }
    set_attributes_config = {
        # plug -> value
        plus_minus + ".operation": 2,
        vector_product + ".normalizeOutput": True,
    }

    for source, target in connections_config.items():
        cmds.connectAttr(source, target)

    for plug, value in set_attributes_config.items():
        cmds.setAttr(plug, value)

    # add interpolation point
    cmds.setAttr(remap + ".value[2].value_FloatValue", 0.25)
    cmds.setAttr(remap + ".value[2].value_Position", 0.25)
    cmds.setAttr(remap + ".value[3].value_FloatValue", 0.5)
    cmds.setAttr(remap + ".value[3].value_Position", 0.5)
    cmds.setAttr(remap + ".value[4].value_FloatValue", 0.75)
    cmds.setAttr(remap + ".value[4].value_Position", 0.75)
    cmds.setAttr(remap + ".value[2].value_Interp", 1)
    cmds.setAttr(remap + ".value[3].value_Interp", 1)
    cmds.setAttr(remap + ".value[4].value_Interp", 1)

    return remap, vector_product


def create_circle_curve(
    name,
    cvs_count,
    color="yellow",
    line_width=1,
    radius=1,
    reverse=False,
):
    """Create a periodic circle curve

    Args:
        name (str): curve name
        cvs_count (int): CVs number
        color (str): curve color
        line_width (int): curve line width
        radius (float): radius size

    Returns:
        str: curve object

    """
    degree = 3

    points = []
    for i in range(cvs_count):
        invert = -1 if reverse else 1
        angle = (2 * math.pi * -i / cvs_count + math.pi / 2) * invert
        x = radius * math.cos(angle)
        y = 0
        z = radius * math.sin(angle)
        points.append((x, y, z))

    periodic_points = points + points[:degree]
    cvs_total = len(periodic_points)
    knot_count = cvs_total + degree - 1
    knots = list(range(knot_count))

    curve = cmds.curve(
        name=name,
        point=periodic_points,
        knot=knots,
        degree=degree,
        periodic=True,
    )
    shape = cmds.listRelatives(curve, shapes=True)[0]
    cmds.rename(shape, curve + "Shape")

    color_idx = rig.control.COLOR_IDX[color]
    cmds.setAttr(curve + ".overrideEnabled", 1)
    cmds.setAttr(curve + ".overrideColor", color_idx)
    cmds.setAttr(curve + ".lineWidth", line_width)

    return curve


def create_locator(
    name,
    parent=None,
    child=None,
    reset=True,
    match_to="parent",
    color="yellow",
    scale=1,
):
    """Create a locator

    Args:
        name (str): locator name
        parent (str): parent object
        child (str): child object
        reset (bool): reset locator or child transforms
            Depending of the match_to
        match_to (str): match locator to parent or child
            Can be "parent" or "child" or node
        color
        scale (float): radius locator size

    Returns:
        str: locator

    """
    loc = cmds.spaceLocator(name=name)[0]
    scales = ["localScale" + y for y in "XYZ"]
    [cmds.setAttr("{}.{}".format(loc, s), scale) for s in scales]

    if parent:
        if match_to == "parent":
            matrix_match_transforms(loc, parent)
        cmds.parent(loc, parent, relative=True)

    if child:
        if match_to == "child":
            matrix_match_transforms(loc, child)
        cmds.parent(child, loc)

    if match_to not in {"parent", "child"}:
        matrix_match_transforms(loc, match_to)

    if reset:
        reset_obj = loc
        reset_attrs = ["translate", "rotate", "scale"]
        if match_to == "child":
            reset_obj = child
            if cmds.objectType(child) == "joint":
                reset_attrs = ["translate", "rotate", "scale", "jointOrient"]
        reset_transforms(reset_obj, reset_attrs)

    if color:
        color_idx = rig.control.COLOR_IDX[color]
        cmds.setAttr(loc + ".overrideEnabled", 1)
        cmds.setAttr(loc + ".overrideColor", color_idx)

    return loc


def create_joint(
    name,
    parent=None,
    child=None,
    reset=True,
    match_to="parent",
    radius=1,
    relative=False,
):
    """Create a joint

    Args:
        name (str): joint name
        parent (str): parent object
        child (str): child object
        reset (bool): reset joint or child transforms
            Depending of the match_to
        match_to (str): match joint to parent or child
            Can be "parent" or "child"
        radius (float): radius joint size

    Returns:
        str: joint

    """
    cmds.select(deselect=True)
    joint = cmds.joint(name=name, radius=radius)

    if parent:
        cmds.parent(joint, parent, relative=relative)
        if match_to == "parent":
            matrix_match_transforms(joint, parent)

    if child:
        if match_to == "child":
            matrix_match_transforms(joint, child)
        cmds.parent(child, joint)

    if match_to and match_to not in {"parent", "child"}:
        matrix_match_transforms(joint, match_to)

    if reset:
        reset_obj = joint
        reset_attrs = ["translate", "rotate", "scale", "jointOrient"]
        if match_to == "child":
            reset_obj = child
            if cmds.objectType(child) != "joint":
                reset_attrs = ["translate", "rotate", "scale"]
        reset_transforms(reset_obj, reset_attrs)

    return joint


def create_joint_hierarchy(
    base_name,
    number,
    parent=None,
    suffix="jnt",
    radius=1,
    index_only=False,
    relative=False,
    end_suffix=None,
):
    """Create joints chain

    Args:
        base_name (str): joint name without suffix
        number (int): number of joints you want to create
        child (str): child object
        parent (str): parent object
        suffix (str): suffix name
            Can be "parent" or "child"
        radius (float): radius joint size
        index_only (bool): for naming apply 0, 1, 2... or root, 1, 2, ..., end

    Returns:
        list: joints hierarchy

    """
    name = "{}_root_{}".format(base_name, suffix)
    if index_only:
        name = "{}_0_{}".format(base_name, suffix)
    joint_root = create_joint(name, parent, radius=radius, relative=relative)

    joints = [joint_root]
    joint = None
    for i in range(number - 1):
        complement_name = str(i + 1)
        if i == number - 2:
            if end_suffix:
                suffix = end_suffix
            if not index_only:
                complement_name = "end"
        name = "{}_{}_{}".format(base_name, complement_name, suffix)
        parent_jnt = joint if joint else joint_root
        joint = create_joint(
            name, parent_jnt, radius=radius, relative=relative
        )
        joints.append(joint)

    return joints


def create_joint_hierarchy_on_guides(
    base_name,
    number,
    guides,
    parent=None,
    suffix="bind",
    index_only=True,
    axis="X",
    end_suffix=None,
):
    """Create joints chain

    Args:
        base_name (str): joint name without suffix
        number (int): number of joints you want to create
        guides (list): joints guides to place hierarchy
        child (str): child object
        parent (str): parent object
        suffix (str): suffix name
            Can be "parent" or "child"
        index_only (bool): for naming apply 0, 1, 2... or root, 1, 2, ..., end
        axis (str): place joints children along this axis

    Returns:
        list: joints hierarchy

    """
    root_guide_radius = 10
    if cmds.objectType(guides[0]) == "joints":
        root_guide_radius = cmds.getAttr(guides[0] + ".radius")

    # create joints
    jnts = create_joint_hierarchy(
        base_name=base_name,
        number=number,
        parent=parent,
        suffix=suffix,
        radius=root_guide_radius,
        index_only=index_only,
        end_suffix=end_suffix,
    )

    # set joints position
    matrix_match_transforms(jnts[0], guides[0])
    if len(jnts) == 1:
        return jnts
    distance = cmds.getAttr(guides[-1] + ".translate" + axis) / (number - 1)
    if len(jnts) > 2:
        for i, jnt in enumerate(jnts[1:-1]):
            matrix_match_transforms(jnt, guides[0])
            move_flags = {f"move{axis}": True}
            cmds.move(
                distance * (i + 1),
                jnt,
                **move_flags,
                relative=True,
                objectSpace=True,
            )
            reset_transforms(jnt, ["scale"])
    matrix_match_transforms(jnts[-1], guides[-1])

    return jnts


def create_hook_on_surface(
    surface,
    uvs=(0.0, 0.0),
    child=None,
    reset=True,
    attrs=("translate", "rotate", "scale"),
    surf_attrs=(
        "position",
        "normalizedNormal",
        "normalizedTangentU",
        "normalizedTangentV",
    ),
    inherits_transform=False,
    remove_child_suffix=True,
    child_axis_order="X-YZ",
    relative=True,
):
    """Create a group attached to a surface UVs coordinates

    Args:
        surface (str): surface object
        uvs (list): uv coordinates
        child (str): object parented to the hook
        reset (bool): reset child transforms
        attrs (list): hook connected attributes with the surface
            This can be usefull to connect only translate or rotate...
        surf_attrs (list): output attributes of the surface point
            This can be usefull to connect only translate or rotate...
        inherits_transform (bool): keep or not inheritsTransform attribute
        remove_suffix (bool): remove suffix from child name or not
        child_axis_order (str): axis translate order

    Returns:
        str: hook group

    """
    name = surface + "_surf"
    if child:
        name = "{}_surf".format(child)
        if remove_child_suffix:
            name = "{}_surf".format("_".join(child.split("_")[:-1]))

    hook = cmds.createNode(
        "transform", name="{}_hook_grp".format(name), skipSelect=True
    )
    posi = cmds.createNode(
        "pointOnSurfaceInfo", name="{}_posi".format(name), skipSelect=True
    )
    fbfmx = cmds.createNode(
        "fourByFourMatrix", name="{}_fbmx".format(name), skipSelect=True
    )
    pkmmx = cmds.createNode(
        "pickMatrix", name="{}_pkmmx".format(name), skipSelect=True
    )
    mmx = cmds.createNode(
        "multMatrix", name="{}_mx".format(name), skipSelect=True
    )
    dmx = cmds.createNode(
        "decomposeMatrix", name="{}_dmx".format(name), skipSelect=True
    )

    if not inherits_transform:
        cmds.setAttr("{}.inheritsTransform".format(hook), 0, lock=True)
    cmds.setAttr("{}.parameterU".format(posi), uvs[0], lock=True)
    cmds.setAttr("{}.parameterV".format(posi), uvs[1], lock=True)

    # connect hook
    cmds.connectAttr(surface + ".worldSpace[0]", posi + ".inputSurface")

    match_indices = {
        "position": 3,
        "normalizedNormal": 0,
        "normalizedTangentU": 1,
        "normalizedTangentV": 2,
    }
    for surf_attr in surf_attrs:
        indice = match_indices[surf_attr]
        for i, axis in enumerate("XYZ"):
            cmds.connectAttr(
                "{}.{}{}".format(posi, surf_attr, axis),
                "{}.in{}{}".format(fbfmx, indice, i),
            )

    cmds.connectAttr(fbfmx + ".output", pkmmx + ".inputMatrix")
    cmds.setAttr(pkmmx + ".useScale", 0, lock=True)
    cmds.setAttr(pkmmx + ".useShear", 0, lock=True)
    cmds.connectAttr(pkmmx + ".outputMatrix", mmx + ".matrixIn[0]")
    cmds.connectAttr(hook + ".parentInverseMatrix[0]", mmx + ".matrixIn[1]")
    cmds.connectAttr(mmx + ".matrixSum", dmx + ".inputMatrix")

    if child:
        matrix_match_transforms(hook, child)

    for attr in attrs:
        cmds.connectAttr(
            "{}.output{}".format(dmx, attr[0].upper() + attr[1:]),
            "{}.{}".format(hook, attr),
        )

    if child:
        try:
            childParent = cmds.listRelatives(child, parent=True, path=True)
        except RuntimeError:
            childParent = None

        cmds.parent(child, hook, relative=relative)
        if childParent:
            cmds.parent(hook, childParent)

        if reset:
            reset_attrs = attrs
            if cmds.objectType(child) == "joint":
                reset_attrs = list(attrs) + ["jointOrient"]
            reset_transforms(child, reset_attrs)

            axis_to_rotation = {
                "X-YZ": (0, 0, 0),
                "XZY": (90, 0, 0),
                "X-Z-Y": (-90, 0, 0),
                "Z-Y-X": (0, 90, 0),
                "-Z-YX": (0, -90, 0),
                "-Y-XZ": (0, 0, 90),
                "YXZ": (0, 0, -90),
                "Y-X-Z": (180, 0, 90),
                "XY-Z": (180, 0, 0),
            }
            rot = axis_to_rotation[child_axis_order]
            cmds.xform(child, rotation=rot, objectSpace=True)

    return hook


def create_proximity_wrap_on_surface(driver, target, name, falloff=10):
    driver_shape = cmds.listRelatives(
        driver, shapes=True, noIntermediate=True
    )[0]
    orig_plug = cmds.deformableShape(driver, createOriginalGeometry=True)[0]

    deformer = cmds.deformer(target, name=name, type="proximityWrap")[0]

    cmds.connectAttr(
        driver_shape + ".worldSpace[0]",
        deformer + ".drivers[0].driverGeometry",
    )
    cmds.connectAttr(
        orig_plug,
        deformer + ".drivers[0].driverBindGeometry",
    )

    cmds.setAttr(deformer + ".wrapMode", 2)
    cmds.setAttr(deformer + ".falloffScale", falloff)

    rig.utils.facial_rig.tag_node(deformer)
    return deformer


def reset_transforms(
    obj, reset_attrs=("translate", "rotate", "scale"), axis="XYZ"
):
    """Reset transforms attributes of an object node

    Args:
        obj (str): object node
        reset_attrs (list): transforms attributes to reset
            Any attributes with "XYZ" after
        axis (list): reset axis

    """
    attrs = [x + y for x in reset_attrs for y in axis]
    for attr in attrs:
        value = 1 if attr.startswith("scale") else 0
        try:
            cmds.setAttr("{}.{}".format(obj, attr), value)
        except RuntimeError:
            continue


def matrix_match_transforms(target, source):
    """Match transforms by matrix"""
    matrix = cmds.xform(source, query=True, matrix=True, worldSpace=True)
    apply_matrix(target, matrix)


def xform_match_transforms(
    target, source, attrs=("translation", "rotation", "scale")
):
    """Match transforms by xform"""
    for attr in attrs:
        if attr in {"translation", "rotation", "scale"}:
            values = cmds.xform(
                source, query=True, **{attr: True}, worldSpace=True
            )
            cmds.xform(target, **{attr: values}, worldSpace=True)


def xform_average_match_transforms(
    target, sources, attrs=("translation", "rotation", "scale")
):
    for attr in attrs:
        if attr not in {"translation", "rotation", "scale"}:
            continue

        summed_pos = [0.0, 0.0, 0.0]
        for source in sources:
            pos = cmds.xform(
                source,
                query=True,
                **{attr: True},
                worldSpace=True,
            )
            summed_pos = [sum_val + p for sum_val, p in zip(summed_pos, pos)]

        count = len(sources)
        avg_pos = [val / count for val in summed_pos]
        cmds.xform(target, **{attr: avg_pos}, worldSpace=True)


def apply_matrix(target, matrix):
    cmds.xform(target, matrix=matrix, worldSpace=True)


def insert_label_side(name, side):
    module_side, typ, rest = name.split("_", 2)
    return "_".join([module_side, typ + side, rest])


def change_label_side(label):
    new_label = None

    label_side = get_label_side(label)
    if label_side in label[1:]:
        label_side_index = label[1:].index(label_side) + 1
        before_label_side = label[:label_side_index]
        after_label_side = label[label_side_index + 1 :]
        other_side = {"R": "L", "L": "R", "M": "M"}.get(label_side, label_side)
        new_label = before_label_side + other_side + after_label_side

    return new_label


def place_by_distance_on_surface(objects, surface, param_u):
    for i, obj in enumerate(objects):
        # calculate distance
        min_v = cmds.getAttr(surface + ".minValueV")
        max_v = cmds.getAttr(surface + ".maxValueV")
        cvs_count = max_v - min_v
        v = (cvs_count / len(objects)) * i + min_v - 1

        # get transforms
        translates = surface_util.parameter_to_point(surface, [param_u, v])
        rotates = surface_util.orient_on_surface(
            surface, translates, rotate_order=0
        )
        rotates[0] -= 180  # make translate order XYZ

        # place obj
        cmds.setAttr(obj + ".t", *translates, type="double3")
        cmds.setAttr(obj + ".r", *rotates, type="double3")
