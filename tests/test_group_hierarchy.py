import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from api.group_transfer import Group, Transfer, apply_import, preflight
from ui.background import background as actual_background
from ui.group_transfer import replacement_selection, run_transfer


class HierarchyDirectory:
    def __init__(self):
        self.records = []
        self.links = set()
        self.calls = []

    async def groups(self):
        return [dict(group) for group in self.records]

    async def populations(self):
        return {"population": "People"}

    async def users(self):
        return []

    async def parents(self, target):
        return {parent for child, parent in self.links if child == target}

    async def direct_members(self, group):
        return []

    async def create_group(self, group):
        group_id = f"id-{group.name}"
        self.calls.append(("create", group.key))
        self.records.append({
            "id": group_id,
            "name": group.name,
            **({"population": {"id": group.scope}} if group.scope != "environment" else {}),
        })
        return group_id

    async def nest_group(self, child, parent):
        self.calls.append(("nest", child, parent))
        self.links.add((child, parent))


def nested_source():
    root = "cn=Root,ou=Groups,dc=example"
    child = "cn=Child,ou=Groups,dc=example"
    leaf = "cn=Leaf,ou=Groups,dc=example"
    return Transfer(
        groups={
            leaf: Group(leaf, "Leaf"),
            child: Group(child, "Child"),
            root: Group(root, "Root"),
        },
        nesting={(child, root), (leaf, child)},
    )


class ParentFirstHierarchyTests(unittest.IsolatedAsyncioTestCase):
    async def test_ldap_dn_hierarchy_creates_and_links_parents_first(self):
        directory = HierarchyDirectory()
        plan = await preflight(directory, nested_source(), "population")
        self.assertEqual([group.key for group in plan.create], [
            "cn=Root,ou=Groups,dc=example",
            "cn=Child,ou=Groups,dc=example",
            "cn=Leaf,ou=Groups,dc=example",
        ])
        self.assertEqual(plan.nest, [
            ("cn=Child,ou=Groups,dc=example", "cn=Root,ou=Groups,dc=example"),
            ("cn=Leaf,ou=Groups,dc=example", "cn=Child,ou=Groups,dc=example"),
        ])
        self.assertEqual(plan.depths, {
            "cn=Root,ou=Groups,dc=example": 0,
            "cn=Child,ou=Groups,dc=example": 1,
            "cn=Leaf,ou=Groups,dc=example": 2,
        })
        lines = plan.review_lines()
        self.assertIn("Hierarchy depth: 0", lines[0])
        self.assertIn("PingOne population: population", lines[0])
        self.assertIn("Hierarchy depth: 1", lines[1])
        self.assertIn("Child depth: 1", lines[3])
        self.assertIn("Child depth: 2", lines[4])

        progress = []
        completed, error = await apply_import(
            directory, plan, lambda *args: progress.append(args)
        )
        self.assertEqual(error, "")
        self.assertEqual(len(completed), 5)
        self.assertEqual([call[0] for call in directory.calls], [
            "create", "create", "create", "nest", "nest",
        ])
        self.assertIn("Creating parent groups...", progress[0][2])
        self.assertIn("Creating child groups (depth 2)...", progress[2][2])
        self.assertIn("Linking nested group hierarchy...", progress[3][2])

    async def test_cycle_and_missing_parent_fail_before_writes(self):
        for data, message in (
            (nested_source(), "Missing group 'cn=Missing,ou=Groups,dc=example'"),
            (nested_source(), "cycle or self-link"),
        ):
            directory = HierarchyDirectory()
            with self.subTest(message=message):
                if message.startswith("Missing"):
                    data.nesting.add((
                        "cn=Leaf,ou=Groups,dc=example",
                        "cn=Missing,ou=Groups,dc=example",
                    ))
                else:
                    data.nesting.add((
                        "cn=Root,ou=Groups,dc=example",
                        "cn=Leaf,ou=Groups,dc=example",
                    ))
                with self.assertRaisesRegex(ValueError, message):
                    await preflight(directory, data, "environment")
                self.assertFalse(directory.calls)


class PopulationToReviewTests(unittest.TestCase):
    def run_csv(self, contents, approve=False, real_worker=False):
        window = Mock() if not real_worker else QtWidgets.QWidget()
        if real_worker:
            window.env_id = Mock(text=Mock(return_value="environment"))
            window.cl_id = Mock(text=Mock(return_value="client"))
            window.cl_sec = Mock(text=Mock(return_value="secret"))
            window.profile_list = Mock(currentText=Mock(return_value="profile"))
            window._read_config = Mock(return_value={})
        window.env_id.text.return_value = "environment"
        window.cl_id.text.return_value = "client"
        window.cl_sec.text.return_value = "secret"
        window.profile_list.currentText.return_value = "profile"
        window._read_config.return_value = {}
        mapping = Mock()
        mapping.exec.return_value = QtWidgets.QDialog.DialogCode.Accepted
        mapping.get_mapping.return_value = {}
        mapping.remember_mapping.return_value = False
        stages = []
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "groups.csv"
            path.write_text(contents, encoding="utf-8")

            def background(_window, _title, work, **kwargs):
                stages.append(kwargs.get("status"))
                return work(lambda *_: None)

            worker = (patch("ui.group_transfer.background", wraps=actual_background) if real_worker
                      else patch("ui.group_transfer.background", side_effect=background))
            with worker as background_mock, \
                 patch("ui.group_transfer.PingOneGroups", return_value=HierarchyDirectory()), \
                 patch("ui.group_transfer.GroupCsvMappingDialog", return_value=mapping), \
                 patch("ui.group_transfer.QtWidgets.QFileDialog.getOpenFileName",
                       return_value=(str(path), "")), \
                 patch("ui.group_transfer.QtWidgets.QInputDialog.getItem",
                       return_value=("Environment-wide (no population)", True)), \
                 patch("ui.group_transfer.replacement_selection", return_value=frozenset()), \
                 patch("ui.group_transfer.review", side_effect=[True, False] if approve else [False]) as review, \
                 patch("ui.group_transfer.write_connection_log"), \
                 patch("ui.group_transfer.QtWidgets.QMessageBox.critical") as critical:
                run_transfer(window, True, "CSV")
        critical.assert_not_called()
        if real_worker:
            window.close()
            window.deleteLater()
            QtWidgets.QApplication.processEvents()
            stages = [call.kwargs.get("status") for call in background_mock.call_args_list]
        return review, stages

    def test_population_confirmation_reaches_parent_first_review(self):
        review, stages = self.run_csv(
            "record_type,group_key,name,child_key,parent_key\n"
            "group,child,Child,,\n"
            "group,root,Root,,\n"
            "nesting,,,child,root\n"
        )
        preview = review.call_args.args[3]
        self.assertIn("Root", preview[0])
        self.assertIn("Hierarchy depth: 0", preview[0])
        self.assertIn("Child", preview[1])
        self.assertIn("Hierarchy depth: 1", preview[1])
        self.assertIn("Environment-wide (no population)", preview[0])
        self.assertEqual(review.call_args.args[4], "Create Groups")
        self.assertEqual(
            stages,
            [
                "Reading source groups and normalizing relationships...",
                "Loading target PingOne populations...",
                "Validating parents, children, users, and target populations...",
            ],
        )

    def test_cycle_opens_error_review_without_create_action(self):
        review, _ = self.run_csv(
            "record_type,group_key,name,child_key,parent_key\n"
            "group,root,Root,,\n"
            "group,child,Child,,\n"
            "nesting,,,child,root\n"
            "nesting,,,root,child\n"
        )
        self.assertIn("Cannot Continue", review.call_args.args[2])
        self.assertIn("cycle or self-link", review.call_args.args[3][0])
        self.assertEqual(len(review.call_args.args), 4)


    def test_create_groups_action_returns_two_pass_summary(self):
        review, stages = self.run_csv(
            "record_type,group_key,name,child_key,parent_key\n"
            "group,child,Child,,\n"
            "group,root,Root,,\n"
            "nesting,,,child,root\n",
            approve=True,
        )
        self.assertEqual(review.call_args_list[0].args[4], "Create Groups")
        summary = review.call_args_list[1].args[2]
        self.assertIn("Created 2 groups", summary)
        self.assertIn("linked 1 nesting relationships", summary)
        self.assertIn("Errors: 0", summary)
        self.assertEqual(stages[3], "Creating groups parent-first, then linking hierarchy and members...")

    def test_real_qt_worker_reaches_import_review(self):
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        review, stages = self.run_csv(
            "record_type,group_key,name,child_key,parent_key\n"
            "group,child,Child,,\n"
            "group,root,Root,,\n"
            "nesting,,,child,root\n",
            real_worker=True,
        )
        self.assertEqual(review.call_args.args[4], "Create Groups")
        self.assertIn("Hierarchy depth: 0", review.call_args.args[3][0])
        self.assertEqual(len(stages), 3)


class ReplacementSelectionTests(unittest.TestCase):
    def test_widget_does_not_replace_source_group_mapping(self):
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        data = Transfer(groups={
            "root": Group("root", "Root"),
            "child": Group("child", "Child"),
        })
        with patch.object(
            QtWidgets.QDialog, "exec",
            return_value=QtWidgets.QDialog.DialogCode.Accepted,
        ):
            selected = replacement_selection(None, data)
        self.assertEqual(selected, frozenset())


if __name__ == "__main__":
    unittest.main()
