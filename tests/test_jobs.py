import json
import threading
import time

from app.extract.base import ExtractedDoc, PageResult
from app.jobs import JobStore


def test_create_persists_and_round_trips(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("notes.pdf", 10)
    assert (tmp_path / job.id / "job.json").exists()
    assert store.get(job.id).filename == "notes.pdf"
    assert store.get(job.id).status == "processing"


def test_list_is_newest_first(tmp_path):
    store = JobStore(tmp_path)
    first = store.create("a.pdf", 1)
    time.sleep(0.01)
    second = store.create("b.pdf", 1)
    assert [job.id for job in store.list()] == [second.id, first.id]


def test_list_survives_a_torn_job_file(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("a.pdf", 1)
    (tmp_path / job.id / "job.json").write_text('{"id": "a"')
    assert store.list() == []


def test_get_rejects_path_traversal(tmp_path):
    store = JobStore(tmp_path)
    assert store.get("../../etc/passwd") is None
    assert store.read_content("../../etc/passwd") is None


def test_concurrent_saves_and_reads_never_expose_partial_json(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("a.pdf", 1)

    def writer():
        for _ in range(50):
            store.save(job)

    threads = [threading.Thread(target=writer) for _ in range(4)]
    for thread in threads:
        thread.start()
    while any(thread.is_alive() for thread in threads):
        assert store.get(job.id) is not None
    for thread in threads:
        thread.join()
    assert json.loads((tmp_path / job.id / "job.json").read_text())["id"] == job.id


def test_complete_records_metadata_and_content(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("a.pdf", 1)
    doc = ExtractedDoc(
        "md body",
        "parse",
        [PageResult(1, "parse", 7), PageResult(2, "pymupdf", 5, "ReadTimeout")],
    )
    done = store.complete(job, doc, 1.5)
    assert done.status == "done"
    assert done.chars == 7
    assert done.pages_total == 2
    assert (done.pages_parse, done.pages_pymupdf) == (1, 1)
    assert done.all_pages_extracted is True
    assert done.elapsed_seconds == 1.5
    assert store.read_content(job.id) == "md body"
    assert store.get(job.id).page_results[1] == {
        "page": 2, "engine": "pymupdf", "chars": 5, "error": "ReadTimeout",
    }


def test_fail_marks_failed_without_content(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("a.pdf", 1)
    assert store.fail(job, "boom").status == "failed"
    assert store.read_content(job.id) is None
    assert store.get(job.id).error == "boom"


def test_recover_interrupted_fails_stale_processing_jobs(tmp_path):
    store = JobStore(tmp_path)
    stale = store.create("a.pdf", 1)
    finished = store.create("b.pdf", 1)
    store.complete(finished, ExtractedDoc("x", "text", [PageResult(1, "text", 1)]), 0.1)
    assert store.recover_interrupted() == 1
    assert store.get(stale.id).status == "failed"
    assert "interrupted" in store.get(stale.id).error
    assert store.get(finished.id).status == "done"
    assert store.recover_interrupted() == 0


def test_job_dirs_are_private(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("a.pdf", 1)
    assert (tmp_path / job.id).stat().st_mode & 0o077 == 0


def test_job_id_is_path_safe(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("../../etc/passwd", 1)
    assert "/" not in job.id and ".." not in job.id
    assert store.get(job.id) is not None


def test_long_filenames_are_capped(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("x" * 500 + ".pdf", 1)
    assert len(job.filename) == 255


def test_delete_removes_the_directory_and_its_output(tmp_path):
    store = JobStore(tmp_path)
    job = store.create("gone.pdf", 12)
    store.write_content(job.id, "# gone")

    assert store.delete(job.id) is True
    assert store.get(job.id) is None
    assert store.read_content(job.id) is None
    assert not (store.root / job.id).exists()


def test_delete_of_something_that_is_not_there_is_false(tmp_path):
    store = JobStore(tmp_path)
    assert store.delete("0123456789ab") is False
    assert store.delete("../escape") is False
