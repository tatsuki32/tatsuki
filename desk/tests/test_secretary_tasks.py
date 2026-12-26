"""The Tasks tab of the Secretary app: what goes to the phone, and how its changes come back (made-up tasks only)."""
import unittest

from desk import secretary_tasks as st


def store(items):
    def change(fn):
        fn(items)
    return change


class SecretaryTasks(unittest.TestCase):
    def test_phone_list_hides_done_replies_and_claude(self):
        tasks = [{"id": "a", "title": "Open", "status": "notyet"}, {"id": "b", "title": "Done", "status": "done"},
                 {"id": "c", "title": "Email reply: hello", "status": "notyet", "source": "mail"},
                 {"id": "d", "title": "By Claude", "status": "notyet", "by": "claude"},
                 {"id": "e", "title": "Gone", "status": "notyet", "deleted": True}]
        ids = [t["id"] for t in st.phone_list(tasks)["tasks"]]
        self.assertEqual(ids, ["a"])

    def test_due_round_trip_is_noon_in_ho_chi_minh(self):
        items = [{"id": "t1", "title": "x", "status": "notyet"}]
        st.apply({"op": "edit", "id": "t1", "fields": {"due": "2026-12-28"}}, store(items))
        self.assertEqual(st.phone_task(items[0])["due"], "2026-12-28")

    def test_edit_only_listed_fields_and_done_records_a_win(self):
        items = [{"id": "t1", "title": "x", "status": "notyet", "clear": {"first": "y"}}]
        wins = []
        st.apply({"op": "edit", "id": "t1", "fields": {"status": "done", "clear": "hack", "planDate": "z"}}, store(items), lambda *a: wins.append(a))
        self.assertEqual(items[0]["status"], "done")
        self.assertEqual(items[0]["clear"], {"first": "y"})
        self.assertIn("doneAt", items[0])
        self.assertEqual(len(wins), 1)

    def test_add_twice_is_once(self):
        items = []
        for _ in range(2):
            st.apply({"op": "add", "id": "tnew", "fields": {"title": "Buy stamps", "plan": "2026-12-27"}}, store(items))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["planDate"], "2026-12-27")
        self.assertEqual(items[0]["source"], "secretary")

    def test_bad_input(self):
        items = [{"id": "t1", "title": "x", "status": "notyet"}]
        self.assertIsNone(st.apply({"op": "edit", "id": "t1", "fields": {}}, store(items)))
        self.assertIsNone(st.apply({"op": "edit", "id": "../x", "fields": {"title": "y"}}, store(items)))
        self.assertIsNone(st.apply({"op": "add", "id": "t2", "fields": {"title": "  "}}, store(items)))


if __name__ == "__main__":
    unittest.main()


class Kinds(unittest.TestCase):
    def test_guess_and_override(self):
        self.assertEqual(st.kind_of({"title": "Esperanto lesson 3"}), "habit")
        self.assertEqual(st.kind_of({"title": "Lunch with Ken"}), "people")
        self.assertEqual(st.kind_of({"title": "Pay the rent"}), "fixed")
        self.assertEqual(st.kind_of({"title": "Write a reflection: English lesson"}), "task")
        self.assertEqual(st.kind_of({"title": "Pay the rent", "ckind": "task"}), "task")
        items = [{"id": "t1", "title": "Pay the rent", "status": "notyet"}]
        st.apply({"op": "edit", "id": "t1", "fields": {"kind": "habit"}}, store(items))
        self.assertEqual(st.phone_task(items[0])["kind"], "habit")
        st.apply({"op": "edit", "id": "t1", "fields": {"kind": ""}}, store(items))
        self.assertEqual(st.phone_task(items[0])["kindBy"], "")
