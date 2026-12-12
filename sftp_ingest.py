"""Pull CSV files over SFTP with verified SSH host keys and feed the same pipeline."""
import argparse
import os
import posixpath
from pathlib import Path
import stat
import core

def download_complete(sftp, directory, name, expected_size, attempts=3):
    path = posixpath.join(directory, name)
    for attempt in range(attempts):
        try:
            before = sftp.stat(path).st_size
            if before != expected_size:
                raise OSError('file is still being uploaded')
            with sftp.open(path, 'rb') as remote:
                content = remote.read(5 * 1024 * 1024 + 1)
            after = sftp.stat(path).st_size
            if before == after == len(content):
                return content
        except OSError:
            if attempt == attempts - 1: raise
    raise OSError('remote file changed during download')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host',required=True)
    parser.add_argument('--port',type=int,default=22)
    parser.add_argument('--user',required=True)
    parser.add_argument('--directory',required=True)
    parser.add_argument('--key',help='Path to private SSH key (optional if using SSH agent)')
    parser.add_argument('--known-hosts',help='Trusted SSH known_hosts file')
    args = parser.parse_args()
    try:
        import paramiko
    except ImportError:
        raise SystemExit('Install optional SFTP dependency: pip install -r requirements-sftp.txt')
    db = Path(__file__).resolve().parent/'bank.db'
    core.initialize(db)
    with paramiko.SSHClient() as client:
        client.load_system_host_keys()
        if args.known_hosts:
            client.load_host_keys(args.known_hosts)
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.connect(args.host,port=args.port,username=args.user,key_filename=args.key,
                       password=os.environ.get('SFTP_PASSWORD'),timeout=15,auth_timeout=15,banner_timeout=15)
        with client.open_sftp() as sftp:
            sftp.get_channel().settimeout(30)
            for entry in sftp.listdir_attr(args.directory):
                if not entry.filename.lower().endswith('.csv') or not stat.S_ISREG(entry.st_mode or 0):
                    continue
                safe_name = Path(entry.filename).name
                if safe_name != entry.filename:
                    print('Skipped unsafe remote name:',entry.filename)
                    continue
                if entry.st_size > 5*1024*1024:
                    print('Skipped oversized file:',entry.filename)
                    continue
                try:
                    content = download_complete(sftp,args.directory,safe_name,entry.st_size)
                    print(entry.filename,core.ingest(db,entry.filename,content))
                except (OSError,ValueError) as exc:
                    print('Rejected file:',entry.filename,str(exc))

if __name__ == '__main__':
    main()
