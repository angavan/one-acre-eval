"""Checks for the farmer's notebook. Run with:  python -m unittest discover tests"""
import unittest

from oneacre.ai.agent import AgentPlayer, system_prompt
from oneacre.sim.characters import StandInCharacters
from oneacre.data import load_config, load_data
from oneacre.sim.farm import Farm
from oneacre.ai.tools import Toolbox

DATA, CFG = load_data(), load_config()


def setup():
    farm = Farm(DATA, 1)
    agent = AgentPlayer.__new__(AgentPlayer)          # just the parts the notebook needs
    agent.notebook, agent.notebook_limit = {}, 300
    return farm, agent, Toolbox(farm, agent)


class TestNotebook(unittest.TestCase):
    def test_pages_create_replace_delete(self):
        farm, agent, box = setup()
        self.assertIn("saved", box.run("write_page", '{"page": "plan", "text": "beans first"}'))
        box.run("write_page", '{"page": "traders", "text": "Dale: careful"}')
        box.run("write_page", '{"page": "plan", "text": "tomatoes now"}')
        self.assertEqual(agent.notebook, {"plan": "tomatoes now", "traders": "Dale: careful"})
        box.run("write_page", '{"page": "plan", "text": ""}')
        self.assertEqual(list(agent.notebook), ["traders"])

    def test_over_the_limit_is_refused_not_cut(self):
        farm, agent, box = setup()
        box.run("write_page", '{"page": "a", "text": "x"}')
        r = box.run("write_page", '{"page": "b", "text": "' + "y" * 400 + '"}')
        self.assertIn("Not saved", r)
        self.assertEqual(agent.notebook, {"a": "x"})        # nothing lost or cut

    def test_the_brief_explains_the_notebook(self):
        farm = Farm(DATA, 1)
        text = system_prompt(farm, StandInCharacters(DATA), CFG["limits"])
        self.assertIn("YOUR NOTEBOOK", text)
        self.assertIn("write_page", text)
        self.assertIn(f"{CFG['limits']['notebook_chars']:,} characters", text)


if __name__ == "__main__":
    unittest.main()


class TestMailbox(unittest.TestCase):
    def test_mail_history_is_kept_and_searchable(self):
        farm = Farm(DATA, 1)
        farm.start_week()
        agent = AgentPlayer.__new__(AgentPlayer)
        agent.notebook, agent.notebook_limit, agent.inbox = {}, 8000, []
        agent.characters = StandInCharacters(DATA)
        box = Toolbox(farm, agent)
        agent.file_mail("grocery", "farmer", "Welcome! We buy tomatoes.", farm)
        self.assertIn("Welcome", box.run("read_inbox", "{}"))
        self.assertIn("No unread", box.run("read_inbox", "{}"))           # read once...
        box.run("send_message", '{"to": "wholesaler", "text": "Price for beans?"}')
        history = box.run("read_mail", '{"trader": "grocery"}')
        self.assertIn("Welcome", history)                                  # ...but still in the mailbox
        self.assertIn("Price for beans?", box.run("read_mail", '{"contains": "beans"}'))
        self.assertEqual(len(agent.inbox), 3)                              # sent + reply kept too
