"""Attachment references that read and convert files without the engine."""

from __future__ import annotations

import asyncio
import gzip
import zlib
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from . import _conversions as convert
from ._attachment_names import attachment_name
from ._lookup import unknown_name

if TYPE_CHECKING:
    import pandas
    import polars
    import pyarrow

    from ._notebook import Notebook
    from ._view import NotebookView


class _File:
    """The registered record of one attachment."""

    def __init__(self, notebook: Notebook, name: str) -> None:
        self._notebook = notebook
        self.name = name

    @property
    def _record(self) -> Mapping[str, Any]:
        return self._notebook.state.files.get(self.name, {})

    @property
    def url(self) -> str | None:
        """URL that provides the bytes, or ``None`` for an unregistered name."""

        return self._record.get("url")

    @property
    def mime_type(self) -> str | None:
        """Media type of the content."""

        return self._record.get("mimeType")

    @property
    def size(self) -> int | None:
        """Size in bytes, if known."""

        return self._record.get("size")

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.name!r})"


class FileReference(_File):
    """A registered attachment. Its reads and conversions need no engine."""

    def read_bytes(self, *, timeout: float | None = 30) -> bytes:
        """Return the exact file content."""

        self._notebook._controller._require_open()
        import urllib.request

        with urllib.request.urlopen(self._record["url"], timeout=timeout) as response:
            data = response.read()
            encodings = response.headers.get("Content-Encoding", "").split(",")
        for encoding in reversed(encodings):
            match encoding.strip().lower():
                case "gzip" | "x-gzip":
                    data = gzip.decompress(data)
                case "deflate":
                    data = zlib.decompress(data)
                case "" | "identity":
                    pass
                case _:
                    raise ValueError(
                        f"Unsupported attachment content encoding: {encoding}"
                    )
        return data

    def _load(
        self, format: str | None, encoding: str | None, timeout: float | None
    ) -> tuple[bytes, str]:
        data = self.read_bytes(timeout=timeout)
        resolved_format = convert.file_format(self.name, self.mime_type, data, format)
        return (
            convert.file_text_encoding(data, resolved_format, encoding),
            resolved_format,
        )

    def to_python(
        self,
        *,
        format: str | None = None,
        encoding: str | None = None,
        timeout: float | None = 30,
    ) -> object:
        """Parse the file. ``format`` overrides the detected format."""

        return convert.file_python(*self._load(format, encoding, timeout))

    def to_polars(
        self,
        *,
        format: str | None = None,
        encoding: str | None = None,
        timeout: float | None = 30,
    ) -> polars.DataFrame:
        """Read the file as a Polars dataframe."""

        convert.require_library("polars")
        return convert.file_polars(*self._load(format, encoding, timeout))

    def to_pandas(
        self,
        *,
        format: str | None = None,
        encoding: str | None = None,
        timeout: float | None = 30,
    ) -> pandas.DataFrame:
        """Read the file as a pandas dataframe with PyArrow-backed columns."""

        convert.require_library("pandas", "pyarrow")
        return convert.file_pandas(*self._load(format, encoding, timeout))

    def to_arrow(
        self,
        *,
        format: str | None = None,
        encoding: str | None = None,
        timeout: float | None = 30,
    ) -> pyarrow.Table:
        """Read the file as a PyArrow table."""

        convert.require_library("pyarrow")
        return convert.file_arrow(*self._load(format, encoding, timeout))


class Files(Mapping[str, FileReference]):
    """Registered attachments, by name."""

    def __init__(self, notebook: Notebook) -> None:
        self._notebook = notebook

    @property
    def aio(self) -> AsyncFiles:
        """The same attachments with awaitable reads."""

        return AsyncFiles(self._notebook)

    def __getitem__(self, name: str) -> FileReference:
        if name not in self:
            raise unknown_name("attachment", name, self)
        return FileReference(self._notebook, attachment_name(name))

    def __iter__(self) -> Iterator[str]:
        return iter(self._notebook.state.files)

    def __contains__(self, name: object) -> bool:
        return (
            isinstance(name, str)
            and attachment_name(name) in self._notebook.state.files
        )

    def __len__(self) -> int:
        return len(self._notebook.state.files)

    def __repr__(self) -> str:
        return f"Files({list(self)!r})"


class AsyncFileReference(_File):
    """An attachment with awaitable reads, through the browser for a view."""

    def __init__(
        self, notebook: Notebook, name: str, view: NotebookView | None
    ) -> None:
        super().__init__(notebook, name)
        self._view = view

    async def read_bytes(self, *, timeout: float | None = 30) -> bytes:
        """Return the exact file content."""

        if self._view is not None:
            return await self._view._read_attachment(self.name, timeout=timeout)
        file = FileReference(self._notebook, self.name)
        return await asyncio.to_thread(file.read_bytes, timeout=timeout)

    async def _load(
        self, format: str | None, encoding: str | None, timeout: float | None
    ) -> tuple[bytes, str]:
        data = await self.read_bytes(timeout=timeout)
        resolved_format = await asyncio.to_thread(
            convert.file_format, self.name, self.mime_type, data, format
        )
        normalized = await asyncio.to_thread(
            convert.file_text_encoding, data, resolved_format, encoding
        )
        return normalized, resolved_format

    async def to_python(
        self,
        *,
        format: str | None = None,
        encoding: str | None = None,
        timeout: float | None = 30,
    ) -> object:
        """Parse the file. ``format`` overrides the detected format."""

        data, resolved_format = await self._load(format, encoding, timeout)
        return await asyncio.to_thread(convert.file_python, data, resolved_format)

    async def to_polars(
        self,
        *,
        format: str | None = None,
        encoding: str | None = None,
        timeout: float | None = 30,
    ) -> polars.DataFrame:
        """Read the file as a Polars dataframe."""

        convert.require_library("polars")
        data, resolved_format = await self._load(format, encoding, timeout)
        return await asyncio.to_thread(convert.file_polars, data, resolved_format)

    async def to_pandas(
        self,
        *,
        format: str | None = None,
        encoding: str | None = None,
        timeout: float | None = 30,
    ) -> pandas.DataFrame:
        """Read the file as a pandas dataframe with PyArrow-backed columns."""

        convert.require_library("pandas", "pyarrow")
        data, resolved_format = await self._load(format, encoding, timeout)
        return await asyncio.to_thread(convert.file_pandas, data, resolved_format)

    async def to_arrow(
        self,
        *,
        format: str | None = None,
        encoding: str | None = None,
        timeout: float | None = 30,
    ) -> pyarrow.Table:
        """Read the file as a PyArrow table."""

        convert.require_library("pyarrow")
        data, resolved_format = await self._load(format, encoding, timeout)
        return await asyncio.to_thread(convert.file_arrow, data, resolved_format)


class AsyncFiles(Mapping[str, AsyncFileReference]):
    """Registered attachments with awaitable reads, by name.

    ``view.files`` also reads names that only the page serves.
    """

    def __init__(self, notebook: Notebook, view: NotebookView | None = None) -> None:
        self._notebook = notebook
        self._view = view

    def __getitem__(self, name: str) -> AsyncFileReference:
        if self._view is None and name not in self._notebook.files:
            raise unknown_name("attachment", name, self)
        return AsyncFileReference(self._notebook, attachment_name(name), self._view)

    def __iter__(self) -> Iterator[str]:
        return iter(self._notebook.files)

    def __contains__(self, name: object) -> bool:
        return name in self._notebook.files

    def __len__(self) -> int:
        return len(self._notebook.files)

    def __repr__(self) -> str:
        return f"AsyncFiles({list(self)!r})"
