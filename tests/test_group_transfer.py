import asyncio
import csv
import io
import json
import tempfile
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

import httpx
from ldap3 import Connection, MOCK_SYNC, Server
from PySide6 import QtWidgets

from api import ldap_groups
from api.group_transfer import (
    Group,
    Membership,
    Transfer,
    apply_import,
    export_pingone_members,
    preflight,
    read_csv,
    write_csv,
    write_members_csv,
)
from api.pingone_groups import PingOneGroups
from ui.group_transfer import (
    _select_group_scope,
    _select_multi_value_delimiter,
    ldap_mapping,
    run_ldap_export,
    run_ldap_import,
    run_pingone_members,
)


class Directory:
    def __init__(self):
        self.records = [{"id": "p", "name": "Parent"}]
        self.links = {("older", "p")}
        self.members = {("old", "p")}
        self.writes = []
        self.fail_once = False

    async def groups(self):
        return self.records + [{"id": "older", "name": "Older"}]

    async def populations(self):
        return {"pop": "People"}

    async def users(self):
        return [{"id": key, "username": name} for key, name in
                (("old", "Former"), ("new", "Present"))]

    async def parents(self, target):
        return {parent for child, parent in self.links if child == target}

    async def direct_members(self, target):
        return [user for user in await self.users() if (user["id"], target) in self.members]

    async def create_group(self, group):
        self.writes.append(("create", group.key))
        self.records.append({"id": group.key, "name": group.name})
        return group.key

    async def nest_group(self, child, parent):
        self.writes.append(("nest", child, parent))
        self.links.add((child, parent))

    async def add_member(self, user, group):
        self.writes.append(("add", user, group))
        self.members.add((user, group))
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("timeout after server committed write")

    async def remove_member(self, user, group):
        self.writes.append(("remove", user, group))
        self.members.remove((user, group))


class GroupTransferTests(unittest.IsolatedAsyncioTestCase):
    async def test_member_only_pingone_export_and_empty_source_replacement(self):
        api = Directory()
        exported = await export_pingone_members(api)
        self.assertEqual(exported.groups.keys(), {"p", "older"})
        self.assertEqual(exported.members, {Membership("p", "Former", "old")})

        plan = await preflight(api, Transfer(), replacement={"p"})
        self.assertEqual(plan.remove, [("old", "p")])

        stream = io.StringIO()
        write_members_csv(stream, exported.members)
        rows = list(csv.DictReader(io.StringIO(stream.getvalue())))
        self.assertEqual(rows[0]["record_type"], "membership")
        self.assertEqual(rows[0]["group_key"], "p")
        self.assertEqual(rows[0]["user_id"], "old")

    async def test_preview_then_partial_write_and_fresh_rerun(self):
        api = Directory()
        data = Transfer({"child": Group("child", "Child", "environment"),
                         "parent": Group("parent", "Parent", "environment")},
                        {("child", "parent")},
                        {Membership("parent", "Present")})
        plan = await preflight(api, data, replacement={"parent"})
        self.assertEqual(api.writes, [])
        self.assertEqual(plan.remove, [("old", "parent")])
        api.fail_once = True
        completed, error = await apply_import(api, plan, lambda *_: None)
        self.assertEqual(len(completed), 2)
        self.assertIn("1 writes not attempted", error)
        self.assertIn(("old", "p"), api.members)
        rerun = await preflight(api, data, replacement={"parent"})
        self.assertEqual(list(rerun.operations()), [("REMOVE direct member", "parent", "old")])
        self.assertFalse((await apply_import(api, rerun, lambda *_: None))[1])
        self.assertEqual(api.writes, [("create", "child"), ("nest", "child", "p"),
                                      ("add", "new", "p"), ("remove", "old", "p")])
        self.assertIn(("older", "p"), api.links)

    async def test_preflight_rejects_bad_target_before_writes(self):
        api = Directory()
        parent = Group("parent", "Parent", "environment")
        for data, error in (
            (Transfer({"parent": parent}, {("parent", "older")}), "cycle"),
            (Transfer(members={Membership("missing", "Present")}), "Missing group"),
            (Transfer(groups={"parent": parent},
                      members={Membership("parent", "Present", "stale")}), "target user"),
            (Transfer(groups={"unscoped": Group("unscoped", "New")}), "target scope"),
            (Transfer(nesting={("p", "older")}), "require all listed"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                await preflight(api, data)
        api.records.append({"id": "p2", "name": "Parent"})
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            await preflight(api, Transfer({"parent": parent}))
        self.assertEqual(api.writes, [])

    async def test_pingone_api_payload_direction_and_direct_only(self):
        calls = []

        class Client:
            base_url = "https://api.pingone.example/v1/environments/test"

            async def get_token(self):
                return "test"

            def _get_auth_headers(self, token):
                return {"Authorization": f"Bearer {token}"}

        def responder(request):
            calls.append(request)
            if request.method == "POST":
                return httpx.Response(200, json={"id": "parent"})
            if request.url.path.endswith("/users"):
                return httpx.Response(200, json={"_embedded": {"users": [{"id": "user"}]}})
            return httpx.Response(200, json={"_embedded": {"groupMemberships": [
                {"id": "parent", "type": "DIRECT"}, {"id": "grandparent", "type": "INDIRECT"},
            ]}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as client:
            api = PingOneGroups(Client(), client)
            await api.nest_group("child", "parent")
            self.assertEqual(await api.parents("child"), {"parent"})
            self.assertEqual(await api.direct_members("parent"), [{"id": "user"}])
        self.assertTrue(calls[0].url.path.endswith("/groups/child/memberOfGroups"))
        self.assertEqual(json.loads(calls[0].content), {"id": "parent"})
        self.assertEqual(calls[-1].url.params["filter"], 'memberOfGroups[id eq "parent" and type eq "DIRECT"]')

    def test_typed_csv_round_trip_and_cell_validation(self):
        data = Transfer({"team": Group("team", 'Team, "A"', "environment"),
                         "parent": Group("parent", "Parent", "environment")},
                        {("team", "parent")}, {Membership("team", "a,b; c")})
        stream = io.StringIO(newline="")
        write_csv(stream, data)
        self.assertEqual(read_csv(io.StringIO(stream.getvalue())), data)
        for cell, delimiter in ((json.dumps(["a;b", "c"]), ""), (r"a\;b;c", ";")):
            stream = io.StringIO(newline="")
            csv.writer(stream).writerows([("record_type", "group_key", "name", "users"),
                                          ("group", "g", "Group", cell)])
            self.assertEqual(read_csv(io.StringIO(stream.getvalue()), "users", delimiter).members,
                             {Membership("g", "a;b"), Membership("g", "c")})
        with self.assertRaisesRegex(ValueError, "CSV line 2"):
            read_csv(io.StringIO("record_type,group_key,name,members\ngroup,g,Group,{}\n"))

    def test_typed_csv_header_errors_are_actionable(self):
        cases = (
            ("name,group_key\nTeam,g\n", "missing required header 'record_type'"),
            ("record_type,group_key,group_key\ngroup,g,g\n", "duplicate headers: 'group_key'"),
            ("record_type,group_key,\ngroup,g,x\n", "blank header"),
        )
        for csv_text, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    read_csv(io.StringIO(csv_text))

    def test_delimiter_guidance_and_scope_defaults_to_current_environment(self):
        with patch.object(QtWidgets.QInputDialog, "getText", return_value=("", True)) as prompt:
            delimiter = _select_multi_value_delimiter(None, "Import Groups (CSV)")
        self.assertEqual(delimiter, ("", True))
        guidance = prompt.call_args.args[2]
        self.assertIn('application exports', guidance)
        self.assertIn('["alice","bob"]', guidance)
        self.assertIn('alice;bob', guidance)
        self.assertIn('Do not use a comma', guidance)
        self.assertIn('backslash', guidance)

        with patch.object(
            QtWidgets.QInputDialog,
            "getItem",
            return_value=("Environment-wide (no population)", True),
        ) as prompt:
            scope = _select_group_scope(None, "Import Groups (CSV)", {"population": "People"})
        self.assertEqual(scope, "environment")
        self.assertEqual(
            prompt.call_args.args[3],
            ["Choose population assignment...", "Environment-wide (no population)", "People [population]"],
        )
        self.assertEqual(prompt.call_args.kwargs["current"], 1)
        self.assertFalse(prompt.call_args.kwargs["editable"])
        guidance = prompt.call_args.args[2]
        self.assertIn('current PingOne environment', guidance)
        self.assertIn('recommended for LDAP imports', guidance)
        self.assertIn('population assignment, not access permissions', guidance)
        self.assertIn('Population can be changed later in PingOne', guidance)
        self.assertIn('conflicting existing groups are not modified', guidance)

    def test_typed_csv_header_mapping(self):
        stream = io.StringIO(newline="")
        csv.writer(stream).writerows([
            ("kind", "team_id", "team_name", "member_names"),
            ("group", "team", "Engineering", json.dumps(["alice", "bob"])),
        ])
        mapping = {
            "kind": "record_type",
            "team_id": "group_key",
            "team_name": "name",
            "member_names": "members",
        }
        data = read_csv(io.StringIO(stream.getvalue()), mapping=mapping)
        self.assertEqual(data.groups["team"].name, "Engineering")
        self.assertIn(Membership("team", "alice"), data.members)

    def test_typed_csv_mapping_rejects_duplicate_targets(self):
        stream = io.StringIO("one,two\na,b\n")
        with self.assertRaisesRegex(ValueError, "Duplicate CSV mappings"):
            read_csv(io.StringIO(stream.getvalue()), mapping={"one": "name", "two": "name"})

    def test_ldap_dialects_and_ranged_values(self):
        user = {"dn": r"cn=Smith\, Alex,ou=users,dc=test", "attributes": {
            "uid": ["alex"], "uniqueIdentifier": ["'0101'B"], "memberOf": ["cn=G,ou=groups,dc=test"]}}
        for attr, reference in (
            ("member", r"CN=Smith\2C Alex,OU=users,DC=test"),
            ("uniqueMember", r"cn=Smith\, Alex,ou=users,dc=test#'0101'B"),
            ("memberUid", "alex"),
            ("memberOf", None),
        ):
            mapping = ldap_groups.DirectoryMapping("ou=groups,dc=test", "ou=users,dc=test",
                                                   "group", attr, "uid", "(objectClass=person)")
            group = {"dn": "cn=G,ou=groups,dc=test", "attributes":
                     {"cn": ["G"], attr: [] if reference is None else [reference]}}
            self.assertEqual(ldap_groups.from_directory([group], [user], mapping).members,
                             {Membership(group["dn"], "alex")})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            ldap_groups.values({"dn": "cn=G", "attributes": {"member;range=0-5": []}}, "member")

    def test_successful_ldap_referrals_do_not_abort_paged_search(self):
        pages = iter([
            (
                [
                    {"type": "searchResEntry", "dn": "cn=One,dc=test", "attributes": {"cn": ["One"]}},
                    {"type": "searchResRef", "uri": ["ldaps://other.test/dc=other"]},
                ],
                {"result": 0, "description": "success", "controls": {
                    ldap_groups.PAGING: {"value": {"cookie": b"next"}},
                }},
            ),
            (
                [{"type": "searchResEntry", "dn": "cn=Two,dc=test", "attributes": {"cn": ["Two"]}}],
                {"result": 0, "description": "success", "controls": {}},
            ),
        ])
        conn = Mock()

        def next_page(*_args, **_kwargs):
            conn.response, conn.result = next(pages)

        conn.search.side_effect = next_page
        entries = ldap_groups.search(conn, "dc=test", "(objectClass=group)", ["cn"])
        self.assertEqual([entry["dn"] for entry in entries], ["cn=One,dc=test", "cn=Two,dc=test"])
        self.assertEqual(conn.search.call_count, 2)

    def test_ldap_search_errors_remain_failures_with_successful_referrals_ignored(self):
        conn = Mock(
            response=[{"type": "searchResRef", "uri": ["ldaps://other.test/dc=other"]}],
            result={"result": 4, "description": "size limit exceeded"},
        )
        with self.assertRaisesRegex(ValueError, "Incomplete LDAP search.*size limit exceeded"):
            ldap_groups.search(conn, "dc=test", "(objectClass=group)", ["cn"])

    def test_ldap_export_round_trip_and_unsupported_nesting_blocks(self):
        conn = Connection(Server("mock-directory"), client_strategy=MOCK_SYNC)
        conn.bind()
        for dn, classes in (("dc=test", ["domain"]), ("ou=groups,dc=test", ["organizationalUnit"]),
                            ("ou=users,dc=test", ["organizationalUnit"])):
            conn.strategy.add_entry(dn, {"objectClass": classes})
        conn.strategy.add_entry(r"cn=Smith\, Alex,ou=users,dc=test",
                                {"objectClass": ["person"], "uid": "alex"})
        data = Transfer({"child": Group("child", "Child"), "parent": Group("parent", "Parent")},
                        {("child", "parent")}, {Membership("child", "alex")})
        for cls, attr in (("posixGroup", "memberUid"), ("groupOfNames", "member")):
            mapping = ldap_groups.DirectoryMapping("ou=groups,dc=test", "ou=users,dc=test",
                                                   cls, attr, "uid", "(objectClass=person)")
            if attr == "memberUid":
                with self.assertRaisesRegex(ValueError, "cannot represent nested groups"):
                    ldap_groups.export_plan(conn, data, mapping)
                self.assertEqual(ldap_groups.directory_entries(conn, mapping)[0], [])
            else:
                writes = ldap_groups.export_plan(conn, data, mapping)
                self.assertEqual([op.dn.split(",")[0] for op in writes], ["cn=Child", "cn=Parent"])
                self.assertFalse(ldap_groups.apply_export(conn, writes, mapping, lambda *_: None)[1])
                self.assertEqual(ldap_groups.export_plan(conn, data, mapping), [])
                out = ldap_groups.from_directory(*ldap_groups.directory_entries(conn, mapping), mapping)
                self.assertEqual(out.nesting, {("cn=Child,ou=groups,dc=test", "cn=Parent,ou=groups,dc=test")})
                self.assertEqual(out.members, {Membership("cn=Child,ou=groups,dc=test", "alex")})

    def test_default_ldap_group_base_uses_profile_domain_components(self):
        self.assertEqual(
            ldap_groups.default_group_base("ou=users,dc=pollicove,dc=net"),
            "ou=Groups,dc=pollicove,dc=net",
        )
        with self.assertRaisesRegex(ValueError, "no domain components"):
            ldap_groups.default_group_base("ou=users,o=example")

    def test_ldap_import_adds_members_and_updates_description_without_removing_members(self):
        conn = Connection(Server("mock-directory"), client_strategy=MOCK_SYNC)
        conn.bind()
        conn.strategy.add_entry("dc=test", {"objectClass": ["domain"]})
        conn.strategy.add_entry("ou=groups,dc=test", {"objectClass": ["organizationalUnit"]})
        conn.strategy.add_entry("ou=users,dc=test", {"objectClass": ["organizationalUnit"]})
        conn.strategy.add_entry(
            "cn=Existing,ou=groups,dc=test",
            {
                "objectClass": ["groupOfNames"],
                "cn": "Existing",
                "description": "Old description",
                "member": ["uid=alice,ou=users,dc=test"],
            },
        )
        for username in ("alice", "bob"):
            conn.strategy.add_entry(
                f"uid={username},ou=users,dc=test",
                {"objectClass": ["person"], "uid": username},
            )
        mapping = ldap_groups.DirectoryMapping(
            "ou=groups,dc=test",
            "ou=users,dc=test",
            "groupOfNames",
            "member",
            "uid",
            "(objectClass=person)",
        )
        data = Transfer(
            {"source-key": Group("source-key", "Existing", description="Updated description")},
            members={
                Membership("source-key", "alice"),
                Membership("source-key", "bob"),
            },
        )
        for invalid_data, message in (
            (
                Transfer(
                    {"source-key": Group("source-key", "Existing")},
                    members={Membership("missing", "alice")},
                ),
                "membership row references a group missing",
            ),
            (
                Transfer(
                    {"source-key": Group("source-key", "Existing")},
                    nesting={("source-key", "missing")},
                ),
                "nesting row references a group missing",
            ),
            (
                Transfer(
                    {"source-key": Group("source-key", "Existing")},
                    members={Membership("source-key", "", "user-id")},
                ),
                "a user_id alone cannot be resolved",
            ),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                ldap_groups.export_plan(conn, invalid_data, mapping)

        writes = ldap_groups.export_plan(conn, data, mapping)
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0].members, ("uid=bob,ou=users,dc=test",))
        self.assertEqual(writes[0].attributes, {"description": "Updated description"})
        completed, error = ldap_groups.apply_export(conn, writes, mapping, lambda *_: None)
        self.assertFalse(error)
        self.assertEqual(completed, [writes[0].label()])

        groups, _ = ldap_groups.directory_entries(conn, mapping, exporting=True)
        self.assertEqual(ldap_groups.values(groups[0], "description"), ["Updated description"])
        self.assertEqual(
            {ldap_groups.dn_key(value) for value in ldap_groups.values(groups[0], "member")},
            {
                ldap_groups.dn_key("uid=alice,ou=users,dc=test"),
                ldap_groups.dn_key("uid=bob,ou=users,dc=test"),
            },
        )

        data_without_description = Transfer(
            {"source-key": Group("source-key", "Existing")},
            members={
                Membership("source-key", "alice"),
                Membership("source-key", "bob"),
            },
        )
        self.assertEqual(ldap_groups.export_plan(conn, data_without_description, mapping), [])

    def test_ldap_membership_only_import_replaces_direct_users_and_preserves_other_values(self):
        conn = Connection(Server("mock-directory"), client_strategy=MOCK_SYNC)
        conn.bind()
        conn.strategy.add_entry("dc=test", {"objectClass": ["domain"]})
        conn.strategy.add_entry("ou=groups,dc=test", {"objectClass": ["organizationalUnit"]})
        conn.strategy.add_entry("ou=users,dc=test", {"objectClass": ["organizationalUnit"]})
        group_dn = "cn=Engineering,ou=groups,dc=test"
        nested_dn = "cn=Nested,ou=groups,dc=test"
        alice_dn = "uid=alice,ou=users,dc=test"
        bob_dn = "uid=bob,ou=users,dc=test"
        conn.strategy.add_entry(
            group_dn,
            {
                "objectClass": ["groupOfNames"],
                "cn": "Engineering",
                "member": [alice_dn, nested_dn, "uid=unresolved,ou=users,dc=test"],
            },
        )
        conn.strategy.add_entry(
            nested_dn,
            {"objectClass": ["groupOfNames"], "cn": "Nested", "member": [alice_dn]},
        )
        for username in ("alice", "bob"):
            conn.strategy.add_entry(
                f"uid={username},ou=users,dc=test",
                {"objectClass": ["person"], "uid": username},
            )
        mapping = ldap_groups.DirectoryMapping(
            "ou=groups,dc=test",
            "ou=users,dc=test",
            "groupOfNames",
            "member",
            "uid",
            "(objectClass=person)",
        )
        data = Transfer(members={Membership(group_dn, "bob")})

        writes = ldap_groups.membership_import_plan(conn, data, mapping, {group_dn})
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0].add, (bob_dn,))
        self.assertEqual(writes[0].remove, (alice_dn,))
        self.assertEqual(set(writes[0].preserve), {
            nested_dn,
            "uid=unresolved,ou=users,dc=test",
        })
        completed, error = ldap_groups.apply_membership_import(
            conn, writes, mapping, lambda *_: None
        )
        self.assertFalse(error)
        self.assertEqual(completed, [writes[0].label()])
        groups, _ = ldap_groups.directory_entries(conn, mapping, exporting=True)
        actual = set(ldap_groups.values(next(
            entry for entry in groups if ldap_groups.dn_key(entry["dn"]) == ldap_groups.dn_key(group_dn)
        ), "member"))
        self.assertEqual(actual, {bob_dn, nested_dn, "uid=unresolved,ou=users,dc=test"})

        with self.assertRaisesRegex(ValueError, "required member"):
            ldap_groups.membership_import_plan(
                conn, Transfer(), mapping, {nested_dn}
            )

    def test_ldap_member_export_contains_direct_users_only(self):
        group = {
            "dn": "cn=Engineering,ou=groups,dc=test",
            "attributes": {
                "cn": ["Engineering"],
                "member": [
                    "uid=alice,ou=users,dc=test",
                    "cn=Nested,ou=groups,dc=test",
                ],
            },
        }
        nested = {
            "dn": "cn=Nested,ou=groups,dc=test",
            "attributes": {"cn": ["Nested"], "member": []},
        }
        user = {
            "dn": "uid=alice,ou=users,dc=test",
            "attributes": {"uid": ["alice"]},
        }
        mapping = ldap_groups.DirectoryMapping(
            "ou=groups,dc=test",
            "ou=users,dc=test",
            "groupOfNames",
            "member",
            "uid",
            "(objectClass=person)",
        )
        data = ldap_groups.members_from_directory([group, nested], [user], mapping)
        self.assertEqual(data.members, {Membership(group["dn"], "alice")})
        self.assertEqual(data.nesting, set())

    def test_ldap_membership_only_import_supports_unique_member_and_member_uid(self):
        for group_class, membership, initial, desired in (
            (
                "groupOfUniqueNames",
                "uniqueMember",
                "uid=alice,ou=users,dc=test",
                "uid=bob,ou=users,dc=test",
            ),
            ("posixGroup", "memberUid", "alice", "bob"),
        ):
            with self.subTest(membership=membership):
                conn = Connection(Server(f"mock-{membership}"), client_strategy=MOCK_SYNC)
                conn.bind()
                conn.strategy.add_entry("dc=test", {"objectClass": ["domain"]})
                conn.strategy.add_entry("ou=groups,dc=test", {"objectClass": ["organizationalUnit"]})
                conn.strategy.add_entry("ou=users,dc=test", {"objectClass": ["organizationalUnit"]})
                group_dn = f"cn=Members,ou=groups,dc=test"
                attributes = {
                    "objectClass": [group_class],
                    "cn": "Members",
                    membership: [initial],
                }
                if membership == "memberUid":
                    attributes["gidNumber"] = "1000"
                conn.strategy.add_entry(group_dn, attributes)
                for username in ("alice", "bob"):
                    conn.strategy.add_entry(
                        f"uid={username},ou=users,dc=test",
                        {"objectClass": ["person"], "uid": username},
                    )
                mapping = ldap_groups.DirectoryMapping(
                    "ou=groups,dc=test",
                    "ou=users,dc=test",
                    group_class,
                    membership,
                    "uid",
                    "(objectClass=person)",
                    first_gid=1000,
                )
                data = Transfer(members={Membership(group_dn, "bob")})

                writes = ldap_groups.membership_import_plan(conn, data, mapping, {group_dn})
                self.assertEqual(writes[0].add, (desired,))
                self.assertEqual(writes[0].remove, (initial,))
                completed, error = ldap_groups.apply_membership_import(
                    conn, writes, mapping, lambda *_: None
                )
                self.assertFalse(error)
                self.assertEqual(completed, [writes[0].label()])
                groups, users = ldap_groups.directory_entries(conn, mapping, exporting=True)
                exported = ldap_groups.members_from_directory(groups, users, mapping)
                self.assertEqual(exported.members, {Membership(group_dn, "bob")})


    async def test_ldap_file_export_writes_only_group_names_for_pingone(self):
        config = {
            "host": "directory.example",
            "port": 389,
            "use_ssl": False,
            "start_tls": False,
            "bind_dn": "cn=admin,dc=example",
            "password": "test-only",
        }
        mapping = ldap_groups.DirectoryMapping(
            "ou=groups,dc=example",
            "ou=users,dc=example",
            "group",
            "member",
            "uid",
            "(objectClass=person)",
        )
        group_dn = "cn=Engineering,ou=groups,dc=example"
        groups = [{
            "dn": group_dn,
            "attributes": {
                "cn": ["Engineering"],
                "description": ["Engineering team"],
                "member": ["uid=missing,ou=users,dc=example"],
            },
        }]
        window = Mock()
        window._choose_ldap_connection.return_value = ("test", {"test": config})
        connection = object()

        with tempfile.TemporaryDirectory() as directory:
            path = f"{directory}/ldap-groups.csv"
            with patch("ui.group_transfer.ldap_mapping", return_value=mapping) as mapping_dialog, \
                 patch("ui.group_transfer.background",
                       side_effect=lambda _window, _title, work, **_kwargs: work(None)), \
                 patch("api.ldap_groups.connect", return_value=nullcontext(connection)) as connect, \
                 patch("api.ldap_groups.search", return_value=groups) as search, \
                 patch("ui.group_transfer.QtWidgets.QMessageBox.warning",
                       return_value=QtWidgets.QMessageBox.StandardButton.Yes) as warning, \
                 patch("ui.group_transfer.QtWidgets.QFileDialog.getSaveFileName",
                       return_value=(path, "CSV files (*.csv)")), \
                 patch("ui.group_transfer.QtWidgets.QMessageBox.information") as information, \
                 patch("ui.group_transfer.QtWidgets.QMessageBox.critical") as critical:
                run_ldap_export(window)

            connect.assert_called_once_with(config, allow_plaintext=True)
            self.assertTrue(mapping_dialog.call_args.kwargs["group_names_only"])
            search.assert_called_once_with(connection, mapping.group_base, "(objectClass=group)", ["cn"])
            warning.assert_called_once()
            critical.assert_not_called()
            information.assert_called_once()
            self.assertIn("Exported 1 groups", information.call_args.args[2])
            with open(path, newline="", encoding="utf-8") as file:
                exported = read_csv(file)
            with open(path, newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 1)
            self.assertEqual(
                {key: value for key, value in rows[0].items() if value},
                {"record_type": "group", "group_key": group_dn, "name": "Engineering"},
            )
        self.assertEqual(
            exported.groups[group_dn],
            Group(group_dn, "Engineering"),
        )
        self.assertFalse(exported.members)
        self.assertFalse(exported.nesting)
        plan = await preflight(Directory(), exported, default_scope="environment")
        self.assertEqual([group.key for group in plan.create], [group_dn])
        self.assertFalse(plan.add)
        self.assertFalse(plan.nest)

    def test_group_name_search_validates_only_group_settings(self):
        mapping = ldap_groups.DirectoryMapping(
            "ou=groups,dc=example", "", "group", "", "", "",
            group_filter="(cn=Engineering)",
        )
        conn = object()
        with patch("api.ldap_groups.search", return_value=[
            {"dn": "cn=Engineering,ou=groups,dc=example", "attributes": {"cn": ["Engineering"]}}
        ]) as search:
            data = ldap_groups.directory_group_names(conn, mapping)
        search.assert_called_once_with(
            conn, mapping.group_base, "(&(objectClass=group)(cn=Engineering))", ["cn"]
        )
        self.assertEqual(len(data.groups), 1)
        with patch("api.ldap_groups.search", return_value=[
            {"dn": "cn=Bad,ou=groups,dc=example", "attributes": {"cn": []}}
        ]):
            with self.assertRaisesRegex(ValueError, "Expected one cn"):
                ldap_groups.directory_group_names(conn, mapping)

    def test_plain_ldap_export_requires_confirmation_and_migration_stays_protected(self):
        config = {
            "host": "directory.example",
            "port": 389,
            "use_ssl": False,
            "start_tls": False,
            "bind_dn": "cn=admin,dc=example",
            "password": "test-only",
        }
        self.assertFalse(ldap_groups.uses_tls(config))
        with self.assertRaisesRegex(ValueError, "requires LDAPS or StartTLS"):
            with ldap_groups.connect(config):
                self.fail("Plain LDAP should remain blocked in the shared migration path.")

        connection = Mock(closed=False)
        with patch("api.ldap_groups.Server") as server, \
             patch("api.ldap_groups.Connection", return_value=connection), \
             patch("api.certificate_discovery.load_certificate", return_value=None):
            with ldap_groups.connect(config, allow_plaintext=True) as connected:
                self.assertIs(connected, connection)

        self.assertEqual(server.call_args.kwargs["port"], 389)
        self.assertFalse(server.call_args.kwargs["use_ssl"])
        connection.start_tls.assert_not_called()
        connection.unbind.assert_called_once()

        window = Mock()
        window._choose_ldap_connection.return_value = ("test", {"test": config})
        with patch("ui.group_transfer.QtWidgets.QMessageBox.warning",
                   return_value=QtWidgets.QMessageBox.StandardButton.No) as warning, \
             patch("ui.group_transfer.ldap_mapping") as mapping, \
             patch("api.ldap_groups.connect") as connect:
            run_ldap_export(window)

        self.assertIn("unencrypted LDAP", warning.call_args.args[2])
        mapping.assert_not_called()
        connect.assert_not_called()

        self.assertTrue(ldap_groups.uses_tls({**config, "start_tls": True}))
        self.assertTrue(ldap_groups.uses_tls({
            **config,
            "host": "ldaps://directory.example",
        }))

    def test_ldap_file_export_reports_empty_results_without_creating_file(self):
        config = {
            "host": "directory.example",
            "port": 636,
            "use_ssl": True,
            "bind_dn": "cn=admin,dc=example",
            "password": "test-only",
        }
        mapping = ldap_groups.DirectoryMapping(
            "ou=groups,dc=example",
            "ou=users,dc=example",
            "group",
            "member",
            "uid",
            "(objectClass=person)",
        )
        window = Mock()
        window._choose_ldap_connection.return_value = ("test", {"test": config})

        with patch("ui.group_transfer.ldap_mapping", return_value=mapping), \
             patch("ui.group_transfer.background",
                   side_effect=lambda _window, _title, work, **_kwargs: work(None)), \
             patch("api.ldap_groups.connect", return_value=nullcontext(object())), \
             patch("api.ldap_groups.directory_group_names", return_value=Transfer()), \
             patch("ui.group_transfer.QtWidgets.QMessageBox.information") as information, \
             patch("ui.group_transfer.QtWidgets.QFileDialog.getSaveFileName") as save_dialog:
            run_ldap_export(window)

        self.assertIn("No LDAP groups were found", information.call_args.args[2])
        save_dialog.assert_not_called()

    def test_plain_ldap_import_requires_confirmation_before_file_selection(self):
        config = {
            "host": "directory.example",
            "port": 389,
            "use_ssl": False,
            "start_tls": False,
            "base_dn": "dc=example,dc=net",
            "bind_dn": "cn=admin,dc=example,dc=net",
            "password": "test-only",
        }
        window = Mock()
        window._choose_ldap_connection.return_value = ("test", {"test": config})

        with patch(
            "ui.group_transfer.QtWidgets.QMessageBox.warning",
            return_value=QtWidgets.QMessageBox.StandardButton.No,
        ) as warning, patch(
            "ui.group_transfer.QtWidgets.QFileDialog.getOpenFileName"
        ) as open_file, patch("api.ldap_groups.connect") as connect:
            run_ldap_import(window)

        self.assertIn("unencrypted LDAP", warning.call_args.args[2])
        open_file.assert_not_called()
        connect.assert_not_called()

    def test_ldap_import_previews_and_applies_typed_csv(self):
        config = {
            "host": "directory.example",
            "port": 389,
            "use_ssl": False,
            "start_tls": True,
            "base_dn": "ou=users,dc=example,dc=net",
            "bind_dn": "cn=admin,dc=example,dc=net",
            "password": "test-only",
        }
        target_mapping = ldap_groups.DirectoryMapping(
            "ou=Groups,dc=example,dc=net",
            "ou=users,dc=example,dc=net",
            "group",
            "member",
            "uid",
            "(objectClass=person)",
        )
        write = ldap_groups.LDAPWrite(
            "cn=Engineering,ou=Groups,dc=example,dc=net",
            True,
            (),
            {"objectClass": ["top", "group"], "cn": "Engineering"},
        )
        mapping_dialog = Mock()
        mapping_dialog.remember_cb = Mock()
        mapping_dialog.exec.return_value = QtWidgets.QDialog.DialogCode.Accepted
        mapping_dialog.get_mapping.return_value = {
            "type": "record_type",
            "key": "group_key",
            "group": "name",
        }
        mapping_dialog.remember_mapping.return_value = False
        window = Mock()
        window._choose_ldap_connection.return_value = ("test", {"test": config})

        with tempfile.TemporaryDirectory() as directory:
            path = f"{directory}\\groups.csv"
            with open(path, "w", newline="", encoding="utf-8") as file:
                csv.writer(file).writerows([
                    ("type", "key", "group"),
                    ("group", "engineering", "Engineering"),
                ])
            with patch(
                "ui.group_transfer.QtWidgets.QFileDialog.getOpenFileName",
                return_value=(path, "CSV files (*.csv)"),
            ), patch(
                "ui.group_transfer.GroupCsvMappingDialog",
                return_value=mapping_dialog,
            ), patch(
                "ui.group_transfer.ldap_mapping",
                return_value=target_mapping,
            ) as ldap_mapping, patch(
                "ui.group_transfer.review",
                side_effect=[True, False],
            ) as review, patch(
                "ui.group_transfer.background",
                side_effect=lambda _window, _title, work, **_kwargs: work(None),
            ), patch(
                "api.ldap_groups.connect",
                return_value=nullcontext(object()),
            ) as connect, patch(
                "api.ldap_groups.export_plan",
                side_effect=[[write], [write]],
            ), patch(
                "api.ldap_groups.apply_export",
                return_value=([write.label()], ""),
            ) as apply_export, patch(
                "ui.group_transfer.QtWidgets.QMessageBox.critical"
            ) as critical:
                run_ldap_import(window)

        ldap_mapping.assert_called_once_with(
            window,
            config,
            False,
            ldap_groups.PROFILES,
            ldap_groups.DirectoryMapping,
            group_base_default="ou=Groups,dc=example,dc=net",
            user_base_default="ou=users,dc=example,dc=net",
        )
        self.assertEqual(connect.call_count, 2)
        self.assertTrue(all(call.kwargs == {"allow_plaintext": True} for call in connect.call_args_list))
        apply_export.assert_called_once()
        self.assertEqual(review.call_count, 2)
        self.assertIn("Created 1 group, updated 0 groups, failed 0 writes", review.call_args.args[2])
        critical.assert_not_called()


class GroupTransferUiTests(unittest.TestCase):
    def test_group_names_mapping_only_shows_group_search_fields(self):
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        labels = []

        def accept(dialog):
            labels.extend(label.text() for label in dialog.findChildren(QtWidgets.QLabel))
            return QtWidgets.QDialog.DialogCode.Accepted

        with patch.object(QtWidgets.QDialog, "exec", new=accept):
            mapping = ldap_mapping(
                None, {"base_dn": "dc=example"}, True, ldap_groups.PROFILES,
                ldap_groups.DirectoryMapping, group_names_only=True,
            )
        self.assertIsNotNone(app)
        self.assertEqual(mapping.group_base, "dc=example")
        self.assertIn("Group base DN", labels)
        self.assertIn("Group object class", labels)
        self.assertNotIn("User base DN", labels)
        self.assertNotIn("User filter", labels)
        self.assertNotIn("New group DN preview", labels)

    def test_pingone_member_import_runs_membership_only_csv(self):
        api = Directory()
        window = Mock()
        window.env_id.text.return_value = "environment"
        window.cl_id.text.return_value = "client"
        window.cl_sec.text.return_value = "secret"
        window.profile_list.currentText.return_value = "profile"
        window._read_config.return_value = {"profile": {}}
        mapping_dialog = Mock()
        mapping_dialog.remember_cb = Mock()
        mapping_dialog.exec.return_value = QtWidgets.QDialog.DialogCode.Accepted
        mapping_dialog.get_mapping.return_value = {
            "type": "record_type",
            "group": "group_key",
            "member": "username",
        }
        mapping_dialog.remember_mapping.return_value = False

        with tempfile.TemporaryDirectory() as directory:
            path = f"{directory}\\members.csv"
            with open(path, "w", newline="", encoding="utf-8") as file:
                csv.writer(file).writerows([
                    ("type", "group", "member"),
                    ("membership", "p", "Present"),
                ])
            with patch(
                "ui.group_transfer.QtWidgets.QFileDialog.getOpenFileName",
                return_value=(path, "CSV files (*.csv)"),
            ), patch(
                "ui.group_transfer.GroupCsvMappingDialog",
                return_value=mapping_dialog,
            ), patch(
                "ui.group_transfer.replacement_selection",
                return_value=frozenset(),
            ), patch(
                "ui.group_transfer.PingOneGroups",
                return_value=api,
            ), patch(
                "ui.group_transfer.background",
                side_effect=lambda _window, _title, work, **_kwargs: work(lambda *_: None),
            ), patch(
                "ui.group_transfer.review",
                side_effect=[True, False],
            ), patch(
                "ui.group_transfer.QtWidgets.QMessageBox.critical"
            ) as critical:
                run_pingone_members(window, True)

        self.assertIn(("add", "new", "p"), api.writes)
        critical.assert_not_called()


if __name__ == "__main__":
    unittest.main()
