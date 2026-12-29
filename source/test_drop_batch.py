from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import hashlib
import os
import unittest
import uuid

import test_share_channel
from drop_batch import Cancelled, CHUNK, Drop, Entry, SIZE, Progress, REQUEST, REQUEST_WINDOW


def armed(ticket, entries):
    return Drop(ticket,entries,handoff=True,physical_up=True,enabled=True)


def fake(payload, checksum=None):
    data = SIZE.pack(len(payload))+payload+SIZE.pack(0)+(checksum or hashlib.sha256(payload).digest())
    return SimpleNamespace(mode="file-sink",active=True,_read=BytesIO(data).read,
                           stream=SimpleNamespace(sendall=lambda data: None))


class BatchTests(test_share_channel.PairFixture):
    def setUp(self):
        super().setUp()
        self.token=uuid.uuid4()
        self.target=self.root.resolve()/"chosen"  # macOS temporary paths may start at /var -> /private/var
        self.target.mkdir()

    def test_many_files_zero_length_duplicates_and_progress(self):
        contents=[b""]+[bytes([i])*i for i in range(1,36)]
        entries=[Entry(f"图片-{i}.txt",len(data)) for i,data in enumerate(contents)]
        entries.append(entries[-1])
        paths=[self.target/e.name for e in entries]
        paths[3].write_bytes(b"existing")
        progress=[]
        requested=[]
        def source(index):
            requested.append(index)
            return BytesIO(contents[index])
        def sender(ch):
            armed(self.token,entries).serve(ch,source)
        def receiver(ch):
            return armed(self.token,entries).receive(ch,paths,self.root,progress.append)
        _,final=self.run_pair("file-source","file-sink",sender,receiver)
        self.assertEqual(final.completed,35)
        self.assertEqual(final.skipped,(3,36))
        self.assertEqual(paths[3].read_bytes(),b"existing")
        self.assertNotIn(3,requested)
        self.assertNotIn(36,requested)
        self.assertLess(final.percent,100)
        self.assertEqual([p.written for p in progress],sorted(p.written for p in progress))
        self.assertEqual(len(list(self.target.iterdir())),36)
        for index in requested:
            self.assertEqual(paths[index].read_bytes(),contents[index])

    def test_request_windows_are_bounded_ordered_and_collision_safe(self):
        sizes=[1024]*33+[CHUNK+1,1,CHUNK,0,5,1]
        entries=[Entry(f"{i}.dat",size) for i,size in enumerate(sizes)]
        entries.extend([Entry("Already.txt",10),Entry("ALREADY.TXT",10)])
        targets=[self.target/entry.name for entry in entries]
        targets[-2].write_bytes(b"keep")
        job=armed(self.token,entries)
        groups=[]
        skips=[]
        consumed=[]
        for i,request in job._requests(targets):
            if request is None:
                skips.append(i)
                continue
            if request:
                rows=list(REQUEST.iter_unpack(request))
                self.assertTrue(all(key==self.token.bytes for key,_ in rows))
                group=[index for _,index in rows]
                self.assertLessEqual(len(group),REQUEST_WINDOW)
                self.assertTrue(len(group)==1 or sum(sizes[index] for index in group)<=CHUNK)
                self.assertEqual(group[0],i)
                groups.append(group)
            consumed.append(i)
        self.assertEqual(skips,[len(sizes),len(sizes)+1])
        self.assertEqual(groups[:2],[list(range(16)),list(range(16,32))])
        self.assertIn([33],groups)
        self.assertEqual(consumed,list(range(len(sizes))))
        self.assertEqual(sum(groups,[]),consumed)
        self.assertEqual(targets[-2].read_bytes(),b"keep")

    def test_cancel_in_window_and_late_collision_do_not_replace_targets(self):
        entries=[Entry("one.bin",1),Entry("two.bin",1),Entry("three.bin",1)]
        paths=[self.target/e.name for e in entries]
        def sender(ch):
            armed(self.token,entries).serve(ch,lambda i:BytesIO(bytes([i])))
        def receiver(ch):
            def race(p):
                if p.completed==1 and not paths[1].exists():paths[1].write_bytes(b"existing")
            return armed(self.token,entries).receive(ch,paths,self.target,race)
        _,end=self.run_pair("file-source","file-sink",sender,receiver)
        self.assertEqual(end.skipped,(1,))
        self.assertEqual([p.read_bytes() for p in paths],[bytes([0]),b"existing",bytes([2])])
        second=self.target/"second"
        second.mkdir()
        job=armed(self.token,entries)
        def stop(progress):
            if progress.written:job.cancel()
        with self.assertRaises(Cancelled):
            job.receive(fake(b"x"),[second/e.name for e in entries],second,stop)
        self.assertEqual(list(second.iterdir()),[])

    def test_bounded_stream_and_exact_commit(self):
        # Default is small for CI. Explicit opt-in tests above the old 128 MiB lab cap.
        size=(130*1024*1024 if os.getenv("DEDGE_LARGE_FIXTURE")=="yes" else 3*CHUNK)+17
        chunks=[]
        class Generated:
            remaining=size
            def read(self,n):
                chunks.append(n)
                length=min(self.remaining,n)
                self.remaining-=length
                return b"x"*length
            def __enter__(self):return self
            def __exit__(self,*args):pass
        entry=Entry("sample.bin",size)
        target=self.target/entry.name
        progress=[]
        def sender(ch):
            armed(self.token,[entry]).serve(ch,lambda i:Generated())
        def report(p):
            if p.percent==100:
                self.assertEqual(target.stat().st_size,size)
            progress.append(p)
        def sink(ch):
            return armed(self.token,[entry]).receive(ch,[target],self.root,report)
        _,final=self.run_pair("file-source","file-sink",sender,sink)
        self.assertLessEqual(max(chunks),CHUNK)
        self.assertEqual(progress[-2].percent,99)
        self.assertEqual(final.percent,100)
        self.assertEqual(final.written,size)
        self.assertEqual(list(self.target.iterdir()),[target])
        with target.open("rb") as f:
            while block:=f.read(CHUNK):
                self.assertEqual(block,b"x"*len(block))

    def test_cancellation_corruption_and_no_retry(self):
        entry=Entry("name.bin",4)
        target=self.target/entry.name
        for corrupt in [True,False]:
            job=armed(self.token,[entry])
            def update(p):
                if not corrupt and p.written: job.cancel()
            with self.assertRaises(ValueError if corrupt else Cancelled):
                job.receive(fake(b"aaaa",bytes(32) if corrupt else None),[target],self.root,update)
            with self.assertRaises(Cancelled):
                job.receive(fake(b"aaaa"),[target],self.root,update)
            self.assertEqual(list(self.target.iterdir()),[])

    def test_optin_native_paths_and_existing_name_race(self):
        entry=Entry("name.bin",4)
        target=self.target/entry.name
        for missing in ["handoff","physical_up","enabled"]:
            flags=dict(handoff=True,physical_up=True,enabled=True)
            flags[missing]=False
            with self.assertRaises(Cancelled):
                Drop(self.token,[entry],**flags).receive(fake(b"aaaa"),[target],self.root,self.fail)
        for urls in [[],[self.root/"other"],[self.root.parent/entry.name]]:
            with self.assertRaises(ValueError):
                armed(self.token,[entry]).receive(fake(b"aaaa"),urls,self.root,self.fail)
        def update(progress):
            if progress.written and not target.exists():target.write_bytes(b"late")
        end=armed(self.token,[entry]).receive(fake(b"aaaa"),[target],self.root,update)
        self.assertEqual(end.skipped,(0,))
        self.assertEqual(target.read_bytes(),b"late")
        self.assertEqual(list(self.target.iterdir()),[target])

    def test_aborted_source_close_never_commits_a_valid_checksum(self):
        from contextlib import contextmanager
        from drop_batch import REQUEST
        entry=Entry("name.bin",4)
        @contextmanager
        def reader():
            yield BytesIO(b"abcd")
            raise ValueError("file changed before close")
        transmitted=[]
        channel=SimpleNamespace(mode="file-source",active=True,
            _read=lambda n:REQUEST.pack(self.token.bytes,0),
            stream=SimpleNamespace(sendall=transmitted.append))
        with self.assertRaisesRegex(ValueError,"file changed"):
            armed(self.token,[entry]).serve(channel,lambda _:reader())
        self.assertEqual(transmitted,[SIZE.pack(4)+b"abcd"])
        with self.assertRaises(ValueError):
            armed(self.token,[Entry("huge",2**63-1),entry])

    @unittest.skipIf(os.name=="nt","Windows denies renames of open temporary files")
    def test_replaced_temporary_path_is_never_committed_or_removed(self):
        entry=Entry("name.bin",4)
        target=self.target/entry.name
        displaced=self.target/"moved"
        def update(progress):
            if progress.written and not displaced.exists():
                temp=next(self.target.glob(".dedge-*"))
                temp.rename(displaced)
                temp.write_bytes(b"unrelated")
        with self.assertRaises(Cancelled):
            armed(self.token,[entry]).receive(fake(b"copy"),[target],self.root,update)
        self.assertFalse(target.exists())
        self.assertEqual(next(self.target.glob(".dedge-*")).read_bytes(),b"unrelated")

    def test_64bit_and_zero_size_progress(self):
        self.assertEqual(Progress(8*1024**3,4*1024**3,2,1,()).percent,50)
        self.assertEqual(Progress(0,0,3,2,()).percent,0)
        self.assertEqual(Progress(0,0,3,3,()).percent,100)
        for name in ("../bad","a:b","bad\\name",".."):
            with self.assertRaises(ValueError):Entry(name,10)


if __name__=="__main__":
    unittest.main()
