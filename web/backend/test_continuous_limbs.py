import unittest
from rig_inputs import require_continuous_limbs
class ContinuousLimbsTest(unittest.TestCase):
    def test_legacy_rejected(self):
        rig={'bones':[{'id':'near_upperarm'},{'id':'near_forearm','parent':'near_upperarm'}],'parts':[{'bone':'near_upperarm'},{'bone':'near_forearm'}]}
        with self.assertRaises(ValueError):require_continuous_limbs(rig)
        rig['parts']=[{'bone':'near_upperarm','mesh':{'vertices':[1]}}]
        require_continuous_limbs(rig)
    def test_rigid_prop_allowed(self):
        require_continuous_limbs({'bones':[{'id':'root'}],'parts':[{'bone':'root'}]})
