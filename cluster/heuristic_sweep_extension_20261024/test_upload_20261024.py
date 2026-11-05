"""Verify the one-command transport without network access."""
import importlib.util
from pathlib import Path
import shlex
import subprocess
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('sweep_upload',HERE/'upload_and_start.py')
u=importlib.util.module_from_spec(spec);spec.loader.exec_module(u)


class UploadTests(unittest.TestCase):
    def test_upload_and_login_shell_commands_are_structured(self):
        with patch('sys.argv',['upload_and_start.py']),patch.object(u.subprocess,'run',return_value=subprocess.CompletedProcess([],0))as run:
            self.assertEqual(u.main(),0)
        self.assertEqual(run.call_count,2)
        rsync,ssh=[call.args[0]for call in run.call_args_list]
        self.assertEqual(rsync[:3],['rsync','-a','--'])
        self.assertTrue(all((HERE/n).is_file()for n in u.PAYLOAD))
        self.assertEqual(ssh[:3],['ssh','-t','julien10@orcd-login.mit.edu'])
        self.assertEqual(shlex.split(ssh[3]),['bash','-l','-c',u.REMOTE_SCRIPT])

    def test_failed_copy_never_starts_upgrade(self):
        with patch('sys.argv',['upload_and_start.py']),patch.object(u.subprocess,'run',return_value=subprocess.CompletedProcess([],23))as run:
            self.assertEqual(u.main(),23)
            self.assertEqual(run.call_count,1)


if __name__=='__main__':unittest.main()
