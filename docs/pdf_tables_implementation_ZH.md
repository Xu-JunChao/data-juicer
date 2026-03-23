# PDF 表格提取功能实现文档

## 概述

本文档详细说明了 Data-Juicer PDF 表格提取功能的实现细节，包括架构设计、核心算法、数据结构和扩展指南。

## 架构设计

### 设计目标

1. **保留文本 - 表格语义关联** - 解决原文本中"如下表所示"失去上下文的问题
2. **结构化存储表格** - 支持多种格式输出（Markdown/CSV/JSON/DataFrame）
3. **跨页表格合并** - 自动识别并合并跨页表格
4. **向后兼容** - 保持与现有 Data-Juicer 架构兼容

### 整体架构

```
┌─────────────────────────────────────────────────────────┐
│                    输入层 (Input)                        │
│                     PDF 文件                              │
└─────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────┐
│               提取层 (Extraction Layer)                  │
│  ┌─────────────────┐  ┌─────────────────┐              │
│  │  pdfplumber     │  │  表格检测        │              │
│  │  文本提取        │  │  bbox 识别       │              │
│  └─────────────────┘  └─────────────────┘              │
└─────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────┐
│               合并层 (Merge Layer)                       │
│  ┌─────────────────────────────────────────────────┐   │
│  │  跨页表格合并算法                                 │   │
│  │  - 表头匹配                                      │   │
│  │  - bbox 对齐检测                                  │   │
│  │  - 页码连续性检查                                │   │
│  └─────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────┐
│              格式化层 (Formatting Layer)                 │
│  ┌───────────┐ ┌───────────┐ ┌───────────┐            │
│  │ Markdown  │ │   CSV     │ │   JSON    │            │
│  └───────────┘ └───────────┘ └───────────┘            │
└─────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────┐
│                输出层 (Output Layer)                     │
│  ┌─────────────────┐  ┌─────────────────┐              │
│  │  text           │  │  meta.pdf_tables│              │
│  │  (纯文本)        │  │  (结构化表格)    │              │
│  ├─────────────────┤  ├─────────────────┤              │
│  │  text_with_     │  │  pdf_table_count│              │
│  │  tables         │  │  has_cross_page │              │
│  │  (嵌入表格)      │  │  ...            │              │
│  └─────────────────┘  └─────────────────┘              │
└─────────────────────────────────────────────────────────┘
```

## 核心实现

### 1. 文本和表格提取

**文件**: `data_juicer/format/pdf_with_tables_formatter.py`

**核心函数**: `extract_text_and_tables_from_pdf()`

```python
def extract_text_and_tables_from_pdf(fn, tgt_path, ...):
    # 1. 打开 PDF
    with pdfplumber.open(fn) as pdf:
        # 2. 逐页处理
        for page in pdf.pages:
            # 3. 提取表格
            tables = page.find_tables()
            
            # 4. 提取非表格文本
            page_text_obj = page
            for bbox in table_bboxes:
                page_text_obj = page_text_obj.outside_bbox(bbox)
            page_text = page_text_obj.extract_text()
            
            # 5. 保存表格信息
            tables_list.append({
                'page': page_num,
                'table': table,
                'bbox': table.bbox,
                ...
            })
```

**关键点**:
- 使用 `outside_bbox()` 移除表格区域提取纯文本
- 同时保留表格的 bbox 信息用于后续处理
- 支持 multiprocessing 并行处理

### 2. 跨页表格合并算法

**核心函数**: `merge_cross_page_tables()`

**合并策略**:

```python
def can_merge(previous_table, current_table):
    """
    判断两个表格是否可以合并
    """
    # 条件 1: 表头相同
    headers_match = compare_headers(prev_header, curr_header)
    
    # 条件 2: bbox 对齐（列位置相近）
    bboxes_aligned = compare_bboxes(prev_bbox, curr_bbox, tolerance=20)
    
    # 条件 3: 页码连续
    pages_continuous = curr_page == max(prev_pages) + 1
    
    return headers_match and bboxes_aligned and pages_continuous
```

**表头匹配算法**:

```python
def headers_match(header1, header2):
    """
    检查表头是否相同（允许空白差异）
    """
    if len(header1) != len(header2):
        return False
    
    for h1, h2 in zip(header1, header2):
        if str(h1).strip() != str(h2).strip():
            return False
    
    return True
```

**bbox 对齐算法**:

```python
def bboxes_aligned(bbox1, bbox2, tolerance=20.0):
    """
    检查两个表格的 x 坐标是否对齐
    """
    x0_aligned = abs(bbox1[0] - bbox2[0]) <= tolerance
    x1_aligned = abs(bbox1[2] - bbox2[2]) <= tolerance
    
    return x0_aligned and x1_aligned
```

**TableProxy 类**:

用于包装合并后的 DataFrame，使其具有 pdfplumber.Table 的接口：

```python
class TableProxy:
    def __init__(self, dataframe):
        self._df = dataframe
    
    def to_pandas(self):
        return self._df
    
    @property
    def row_count(self):
        return self._df.shape[0]
    
    def extract(self):
        return [self._df.columns.tolist()] + self._df.values.tolist()
```

### 3. 表格格式化

支持多种输出格式：

```python
def format_table(table_df, format_type):
    if format_type == "markdown":
        return table_df.to_markdown(index=False)
    elif format_type == "csv":
        return table_df.to_csv(index=False)
    elif format_type == "json":
        return table_df.to_json(orient='records', force_ascii=False)
    elif format_type == "dataframe":
        return table_df.to_dict('records')
```

### 4. 文本嵌入策略

将表格插入到文本中的对应位置：

```python
# 按页插入表格
for table_meta in tables_metadata:
    for page_num in table_meta['pages']:
        page_idx = page_num - 1
        if 0 <= page_idx < len(text_parts):
            # 在对应页面文本末尾插入表格
            table_mark = f"\n{table_meta['id']}\n{table_meta['content']}\n"
            text_with_tables_parts[page_idx] += table_mark
```

**注意**: 当前实现是简单地将表格追加到对应页面的文本末尾。更智能的实现需要：
1. 根据 bbox 的 y 坐标确定表格在文本中的位置
2. 使用文本定位算法找到表格的上下文
3. 在合适的位置插入表格标记

## 数据结构

### 输出数据结构

```json
{
  "text": "纯文本内容（不含表格）",
  
  "text_with_tables": "文本中嵌入表格的完整内容",
  
  "meta": {
    "pdf_tables": [
      {
        "id": "TABLE_0",
        "pages": [1, 2],
        "is_cross_page": true,
        "row_count": 10,
        "col_count": 3,
        "content": "| 列 1 | 列 2 | 列 3 |\n|...|...|...|",
        "header": ["列 1", "列 2", "列 3"],
        "dataframe": [{"列 1": "值 1", ...}, ...],
        "bbox": [[x0, y0, x1, y1], ...]
      }
    ],
    "pdf_table_count": 1,
    "has_cross_page_tables": true,
    "source_file": "path/to/file.pdf",
    "page_count": 10
  }
}
```

### 关键字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `text` | string | 纯文本内容（不含表格） |
| `text_with_tables` | string | 嵌入表格的文本，适合 LLM 处理 |
| `meta.pdf_tables` | array | 结构化表格数组 |
| `meta.pdf_tables[].id` | string | 表格唯一标识符 |
| `meta.pdf_tables[].pages` | array | 表格所在的页码 |
| `meta.pdf_tables[].is_cross_page` | boolean | 是否为跨页表格 |
| `meta.pdf_tables[].content` | string | 表格内容（格式由配置决定） |
| `meta.pdf_tables[].dataframe` | array | DataFrame 格式（dict 数组） |
| `meta.pdf_tables[].bbox` | array | 表格 bounding box |

## 配置参数

### PdfWithTablesFormatter 参数

```python
PdfWithTablesFormatter(
    dataset_path: str,          # PDF 文件目录
    suffixes: List[str],        # 文件后缀 ['.pdf']
    output_mode: str,           # 'hybrid' | 'text_only' | 'tables_only'
    embed_tables: bool,         # 是否在文本中嵌入表格
    merge_cross_page: bool,     # 是否合并跨页表格
    table_format: str,          # 'markdown' | 'csv' | 'json' | 'dataframe'
    min_table_rows: int,        # 最小表格行数
    min_table_cols: int,        # 最小表格列数
    add_suffix: bool,           # 是否添加文件后缀
    **kwargs
)
```

### 参数说明

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `output_mode` | 'hybrid' | 输出模式 |
| `embed_tables` | True | 在文本中嵌入表格 |
| `merge_cross_page` | True | 合并跨页表格 |
| `table_format` | 'markdown' | 表格输出格式 |
| `min_table_rows` | 2 | 最小表格行数（过滤小表格） |
| `min_table_cols` | 2 | 最小表格列数 |

## 性能优化

### 1. 多进程处理

```python
pool = Pool(num_proc)
for pdf_file in pdf_files:
    pool.apply_async(
        func=extract_text_and_tables_from_pdf,
        args=(pdf_file, extracted_json_path, ...)
    )
pool.close()
pool.join()
```

### 2. 表格过滤

通过 `min_table_rows` 和 `min_table_cols` 参数过滤小表格，减少处理开销：

```python
if table.row_count < min_table_rows or table.col_count < min_table_cols:
    continue  # 跳过小表格
```

### 3. 缓存机制

提取结果缓存到 `DATA_JUICER_CACHE_HOME` 目录，避免重复处理：

```python
extracted_dataset_path = os.path.join(
    DATA_JUICER_CACHE_HOME, 
    "pdf_with_tables",
    os.path.basename(os.path.abspath(self.dataset_path))
)
```

## 扩展指南

### 1. 添加新的表格格式支持

```python
# 在 extract_text_and_tables_from_pdf() 中添加
elif table_format == "custom":
    table_content = custom_format_function(table_df)
```

### 2. 集成 Camelot 提升精度

```python
import camelot

def extract_tables_with_camelot(pdf_path):
    tables = camelot.read_pdf(pdf_path, pages='all', flavor='lattice')
    
    results = []
    for table in tables:
        results.append({
            'page': table.page,
            'content': table.df.to_markdown(),
            'accuracy': table.accuracy,
        })
    
    return results
```

### 3. 智能表格位置定位

```python
def insert_table_at_position(text, bbox, table_content):
    """
    根据 bbox 的 y 坐标，将表格插入到文本的对应位置
    """
    # 1. 将文本按行分割
    text_lines = text.split('\n')
    
    # 2. 计算 bbox 的 y 坐标对应的行号
    # (需要知道字体大小和行间距)
    target_line = estimate_line_from_y(bbox[1])
    
    # 3. 在对应位置插入表格
    text_lines.insert(target_line, table_content)
    
    return '\n'.join(text_lines)
```

### 4. 添加表格质量评估

```python
def evaluate_table_quality(table_meta):
    """
    评估表格提取质量
    """
    score = 0
    
    # 检查空单元格比例
    empty_ratio = count_empty_cells(table_meta) / total_cells(table_meta)
    if empty_ratio < 0.1:
        score += 30
    
    # 检查行列数合理性
    if table_meta['row_count'] >= 2 and table_meta['col_count'] >= 2:
        score += 30
    
    # 检查表头是否为空
    if table_meta['header'] and all(table_meta['header']):
        score += 40
    
    return score
```

## 测试与验证

### 1. 单元测试

```bash
# 运行测试脚本
python test_pdf_tables_extraction.py
```

### 2. 人工验证

```python
# 检查提取结果
import json

with open('result.jsonl', 'r') as f:
    for line in f:
        sample = json.loads(line)
        
        # 检查文本和表格
        print(f"文本长度：{len(sample['text'])}")
        print(f"表格数量：{sample['meta']['pdf_table_count']}")
        
        # 检查跨页表格
        for table in sample['meta']['pdf_tables']:
            if table['is_cross_page']:
                print(f"发现跨页表格：{table['pages']}")
```

### 3. 对比验证

与原始 pdfplumber 提取结果对比：

```python
# 使用原始 TextFormatter 提取
from data_juicer.format.text_formatter import extract_txt_from_pdf

# 使用新的 PdfWithTablesFormatter 提取
from data_juicer.format.pdf_with_tables_formatter import extract_text_and_tables_from_pdf

# 对比文本内容（应该一致）
```

## 已知限制

### 1. 跨页表格合并限制

- ⚠️ 仅支持表头完全相同的跨页表格
- ⚠️ 不支持表头变化的复杂表格
- ⚠️ bbox 对齐检测可能误判

### 2. 表格位置定位

- ⚠️ 当前简单地将表格追加到页面文本末尾
- ⚠️ 未实现基于 y 坐标的精确位置定位
- ⚠️ 可能影响文本 - 表格的语义关联

### 3. 扫描版 PDF

- ❌ 不支持扫描版 PDF（需要 OCR）
- ⚠️ pdfplumber 无法提取图片中的文字

### 4. 复杂表格

- ⚠️ 不支持嵌套表格
- ⚠️ 不支持合并单元格的复杂表格
- ⚠️ 多层表头可能识别不准确

## 未来改进方向

1. **智能位置定位** - 基于 bbox 和文本布局的精确表格插入
2. **OCR 集成** - 支持扫描版 PDF 的表格提取
3. **复杂表格支持** - 嵌套表格、合并单元格等
4. **表格语义理解** - 使用 LLM 理解表格结构和含义
5. **表格质量评估** - 自动评估提取质量并标记可疑表格

## 参考资料

- [pdfplumber 官方文档](https://github.com/jsvine/pdfplumber)
- [Camelot 表格提取](https://camelot-py.readthedocs.io/)
- [Data-Juicer 开发者指南](../docs/DeveloperGuide_ZH.md)
- [Data-Juicer Formatter 架构](../data_juicer/format/formatter.py)
