import os
from multiprocessing import Pool
from typing import Optional

import pandas as pd
import pdfplumber
from datasets import Dataset, concatenate_datasets, load_dataset
from docx import Document
from loguru import logger

from data_juicer.utils.cache_utils import DATA_JUICER_CACHE_HOME
from data_juicer.utils.file_utils import find_files_with_suffix
from data_juicer.utils.constant import MetaKeys

from .formatter import FORMATTERS, LocalFormatter, add_suffixes, unify_format


def extract_txt_from_docx(fn, tgt_path):
    """
    Extract text from a docx file and save to target path.

    :param fn: path to input pdf file
    :param tgt_path: path to save text file.
    """
    doc = Document(fn)
    text = [para.text for para in doc.paragraphs if para.text.strip()]
    base_fn = os.path.basename(fn).lower().replace(".docx", ".txt")
    with open(os.path.join(tgt_path, base_fn), "w") as f:
        f.write("\n".join(text))


def extract_txt_from_pdf(
    fn,
    tgt_path,
    extract_tables=False,
    embed_tables=True,
    table_format="markdown",
    min_table_rows=2,
    min_table_cols=2,
):
    """
    Extract text from a PDF file and save to target path.

    :param fn: path to input PDF file
    :param tgt_path: path to save extracted data
    :param extract_tables: whether to extract tables (default: False)
    :param embed_tables: whether to embed tables in text
    :param table_format: format for tables ('markdown', 'csv', 'json')
    :param min_table_rows: minimum table rows to extract
    :param min_table_cols: minimum table columns to extract
    :return: dict with text path and optional metadata
    """
    try:
        with pdfplumber.open(fn) as pdf:
            text_parts = []
            tables_data = []

            for page in pdf.pages:
                page_tables = []
                table_bboxes = []

                # 1. Find all tables
                tables = page.find_tables()

                for table in tables:
                    table_data = table.extract()
                    if not table_data:
                        continue

                    # Filter small tables
                    row_count = len(table_data)
                    col_count = len(table_data[0]) if table_data[0] else 0

                    if row_count < min_table_rows or col_count < min_table_cols:
                        continue

                    table_bboxes.append(table.bbox)

                    # Convert to DataFrame
                    try:
                        table_df = pd.DataFrame(table_data[1:], columns=table_data[0])

                        # Format table content
                        if table_format == "markdown":
                            table_content = table_df.to_markdown(index=False)
                        elif table_format == "csv":
                            table_content = table_df.to_csv(index=False)
                        elif table_format == "json":
                            table_content = table_df.to_json(
                                orient="records", force_ascii=False
                            )
                        else:
                            table_content = table_df.to_markdown(index=False)

                        page_tables.append(
                            {
                                "page": page.page_number,
                                "content": table_content,
                                "dataframe": table_df.to_dict("records"),
                                "header": list(table_df.columns),
                                "bbox": table.bbox,
                                "row_count": row_count - 1,
                                "col_count": col_count,
                            }
                        )
                    except Exception as e:
                        logger.warning(f"Failed to convert table to DataFrame: {e}")
                        continue

                # 2. Extract text (excluding tables)
                page_text_obj = page
                for bbox in table_bboxes:
                    page_text_obj = page_text_obj.outside_bbox(bbox)

                page_text = page_text_obj.extract_text() if page_text_obj else ""

                # Remove page number
                if page_text:
                    page_num_str = str(page.page_number)
                    if page_text.rstrip().endswith(page_num_str):
                        page_text = page_text.rstrip()[: -len(page_num_str)]

                # 3. Embed tables in text if enabled
                if extract_tables and embed_tables and page_tables:
                    for table_info in page_tables:
                        table_mark = f"\n[TABLE]\n{table_info['content']}\n"
                        page_text += table_mark
                    tables_data.extend(page_tables)

                if page_text.strip():
                    text_parts.append(page_text)

            # 4. Save text to file
            base_fn = os.path.basename(fn).lower().replace(".pdf", ".txt")
            txt_path = os.path.join(tgt_path, base_fn)
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write("\n\n".join(text_parts))

            # 5. Save metadata if table extraction enabled
            meta_path = None
            if extract_tables:
                meta_path = txt_path.replace(".txt", ".meta.json")
                meta = {
                    "pdf_tables": tables_data,
                    "pdf_table_count": len(tables_data),
                    "source_file": fn,
                    "page_count": len(pdf.pages),
                }
                import json

                with open(meta_path, "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False, indent=2)

            return {"txt_path": txt_path, "meta_path": meta_path}

    except Exception as e:
        logger.error(f"Failed to extract text from {fn}: {e}")
        return {"txt_path": None, "meta_path": None, "error": str(e)}


@FORMATTERS.register_module()
class TextFormatter(LocalFormatter):
    """
    The class is used to load and format text-type files.

    e.g. `['.txt', '.pdf', '.cpp', '.docx']`
    """

    SUFFIXES = [
        ".docx",
        ".pdf",
        ".txt",
        ".md",
        ".tex",
        ".asm",
        ".bat",
        ".cmd",
        ".c",
        ".h",
        ".cs",
        ".cpp",
        ".hpp",
        ".c++",
        ".h++",
        ".cc",
        ".hh",
        ".C",
        ".H",
        ".cmake",
        ".css",
        ".dockerfile",
        ".f90",
        ".f",
        ".f03",
        ".f08",
        ".f77",
        ".f95",
        ".for",
        ".fpp",
        ".go",
        ".hs",
        ".html",
        ".java",
        ".js",
        ".jl",
        ".lua",
        ".markdown",
        ".php",
        ".php3",
        ".php4",
        ".php5",
        ".phps",
        ".phpt",
        ".pl",
        ".pm",
        ".pod",
        ".perl",
        ".ps1",
        ".psd1",
        ".psm1",
        ".py",
        ".rb",
        ".rs",
        ".sql",
        ".scala",
        ".sh",
        ".bash",
        ".command",
        ".zsh",
        ".ts",
        ".tsx",
        ".vb",
        "Dockerfile",
        "Makefile",
        ".xml",
        ".rst",
        ".m",
        ".smali",
    ]

    def __init__(
        self,
        dataset_path,
        suffixes=None,
        add_suffix=False,
        extract_tables=False,
        embed_tables_in_text=True,
        table_format="markdown",
        min_table_rows=2,
        min_table_cols=2,
        **kwargs,
    ):
        """
        Initialization method.

        :param dataset_path: a dataset file or a dataset directory
        :param suffixes: files with specified suffixes to be processed
        :param add_suffix: Whether to add file suffix to dataset meta info
        :param extract_tables: Whether to extract tables from PDF (default: False)
        :param embed_tables_in_text: Whether to embed tables in text
        :param table_format: Format for extracted tables
        :param min_table_rows: Minimum table rows to extract
        :param min_table_cols: Minimum table columns to extract
        :param kwargs: extra args
        """
        super().__init__(
            dataset_path=dataset_path,
            suffixes=suffixes if suffixes else self.SUFFIXES,
            type="text",
            add_suffix=add_suffix,
            **kwargs,
        )
        self.dataset_path = dataset_path
        self.add_suffix = add_suffix
        self.extract_tables = extract_tables
        self.embed_tables_in_text = embed_tables_in_text
        self.table_format = table_format
        self.min_table_rows = min_table_rows
        self.min_table_cols = min_table_cols

    def load_dataset(self, num_proc: Optional[int] = None, global_cfg=None) -> Dataset:
        """
        Load a dataset from local text-type files.

        :param num_proc: number of processes when loading the dataset
        :param global_cfg: the global cfg used in consequent processes,
        :return: unified_format_dataset.
        """
        extracted_dataset_path = os.path.join(
            DATA_JUICER_CACHE_HOME,
            "text_formatter",
            os.path.basename(os.path.abspath(self.dataset_path)),
        )

        for file_type in self.data_files:
            if file_type == ".docx" or file_type == ".pdf":
                extracted_filetype_path = os.path.join(
                    extracted_dataset_path, file_type.strip(".")
                )
                if not os.path.exists(extracted_filetype_path):
                    os.makedirs(extracted_filetype_path)

                logger.info(
                    "Extracting text from {} files...".format(file_type.strip("."))
                )
                if self.extract_tables:
                    logger.info("Table extraction is enabled.")

                extract_func = extract_txt_from_docx
                if file_type == ".pdf":
                    from functools import partial

                    extract_func = partial(
                        extract_txt_from_pdf,
                        extract_tables=self.extract_tables,
                        embed_tables=self.embed_tables_in_text,
                        table_format=self.table_format,
                        min_table_rows=self.min_table_rows,
                        min_table_cols=self.min_table_cols,
                    )

                pool = Pool(num_proc)
                results = []
                for data_file in self.data_files[file_type]:
                    result = pool.apply_async(
                        func=extract_func,
                        args=(data_file, extracted_filetype_path),
                    )
                    results.append(result)
                pool.close()
                pool.join()

                # Get extracted txt files
                extracted_txt_files = []
                for result in results:
                    try:
                        res = result.get()
                        if (
                            res
                            and res.get("txt_path")
                            and os.path.exists(res["txt_path"])
                        ):
                            extracted_txt_files.append(res["txt_path"])
                    except Exception as e:
                        logger.error(f"Error processing file: {e}")

                self.data_files[file_type] = extracted_txt_files
                logger.info(
                    f"Extracted {len(extracted_txt_files)} text files from {file_type}"
                )

        # Load text dataset
        _num_proc = self.kwargs.pop("num_proc", 1)
        num_proc = num_proc or _num_proc
        logger.info(f"Loading dataset with num_proc: {num_proc}")
        datasets = load_dataset(
            "text",
            data_files={
                key.strip("."): self.data_files[key] for key in self.data_files
            },
            sample_by="document",
            num_proc=num_proc,
            **self.kwargs,
        )
        # Add suffix info if needed
        if self.add_suffix:
            logger.info("Add suffix info into dataset...")
            datasets = add_suffixes(datasets, num_proc)
        else:
            datasets = concatenate_datasets([ds for _, ds in datasets.items()])
        return unify_format(
            datasets, text_keys=self.text_keys, num_proc=num_proc, global_cfg=global_cfg
        )
