from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from director.messages_store import MessagesStore
from director.teaching_hours import TeachingHours, DEFAULT_HOURS, validate, from_schapps
from director.school_import import open_schapps

class TeachingHoursTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=MessagesStore(Path(self.temp.name))
        self.store.create("demo-test")
        self.hours=TeachingHours(self.store)

    def test_default_and_validation(self):
        self.assertEqual(self.hours.all(),list(DEFAULT_HOURS))
        self.hours.save([("10:00","10:45"),("08:15","09:00")])
        self.assertEqual(self.hours.all(),[("08:15","09:00"),("10:00","10:45")])
        for bad in ([],[("09:00","08:00")],[("08:00","09:00"),("08:30","10:00")],
                    [("25:00","26:00")],list(DEFAULT_HOURS)*3):
            with self.assertRaises(ValueError):validate(bad)

    def test_schedule(self):
        def remaining(day,hour,minute):
            return self.hours.remaining(datetime(2026,12,day,hour,minute))
        for h,m,period in [(7,30,1),(8,20,1),(9,0,2),(9,45,3),(10,45,4)]:
            self.assertEqual(remaining(18,h,m)[0][0],period)
        self.assertFalse(remaining(18,13,15))
        self.assertFalse(remaining(19,8,30))

    def test_import(self):
        # Fixture generated with SchoolDataCodec.encode from sch-apps/index.html.
        source=open_schapps(Path(__file__).parent/"data"/"schapps-hours-demo.data","example-password")
        self.assertEqual(from_schapps(source,"2026-2027"),[
            ("morning","1η",("08:15","09:00")),("early","Πριν",None)])
