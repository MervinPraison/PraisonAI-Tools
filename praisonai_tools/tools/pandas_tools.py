"""Pandas tools for data manipulation and analysis.

Usage:
    from praisonai_tools.tools import pandas_tools
    df = pandas_tools.read_csv("data.csv")
    df = pandas_tools.filter_data(df, "column > 5")
    summary = pandas_tools.get_summary(df)

    # or
    from praisonai_tools.tools.pandas_tools import read_csv, filter_data, get_summary
    df = read_csv("data.csv")
"""

import logging
import math
import re
from typing import List, Dict, Union, Optional, Any
from importlib import util
import json
import os

from praisonai_tools.tools import _expression

# Import pandas for type hints, but don't use it until we check it's installed
if util.find_spec("pandas") is not None:
    import pandas as pd
    import numpy as np
else:
    # Create a placeholder for type hints
    class pd:
        DataFrame = None

def _convert_to_serializable(obj: Any) -> Any:
    """Convert numpy/pandas types to JSON serializable Python types."""
    if isinstance(obj, (np.integer, np.floating)):
        return obj.item()
    elif isinstance(obj, np.ndarray):
        return obj.tolist()
    elif isinstance(obj, pd.Series):
        return obj.to_list()
    elif isinstance(obj, pd.DataFrame):
        return obj.to_dict(orient='records')
    return obj

def _plain(value: Any) -> Any:
    """Return a cell as text, number, bool, list, dict or None."""
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, np.ndarray):
        return value.tolist()
    if pd.api.types.is_scalar(value) and pd.isna(value):
        return None
    if hasattr(value, "isoformat"):  # dates
        return value.isoformat()
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if isinstance(value, (str, int, float)) else str(value)

# The start of a code such as 007, which is not a number
_CODE = r"\s*[+-]?0\d"

def _to_frame(data: Any) -> pd.DataFrame:
    """Return a DataFrame for a DataFrame, a list of rows, JSON text of rows, or the path of a CSV or Excel file."""
    if isinstance(data, pd.DataFrame):
        return data
    if isinstance(data, str):
        if os.path.isfile(data):
            read = pd.read_excel if data.lower().endswith((".xlsx", ".xls")) else pd.read_csv
            df = read(data)
            # pandas takes 007 for 7 and the text NA for an empty cell. Numbers with empty cells stay numbers.
            texts = read(data, dtype=str, keep_default_na=False, na_values=[""])
            for column in df.columns:
                text, empty = texts[column], df[column].isna()
                if pd.api.types.is_numeric_dtype(df[column]) and not empty.all():
                    if text.str.match(_CODE, na=False).any():
                        df[column] = text
                elif (empty & text.notna()).any():
                    df[column] = df[column].astype(object).where(~empty, text)
            return df
        try:
            data = json.loads(data)
        except ValueError:
            raise ValueError("Expected a list of rows, JSON text of rows, or the path of an existing CSV or Excel file") from None
    df = pd.DataFrame(data)
    for column in df.columns:
        # read_csv of praisonai_tools returns numbers as text. Codes such as 007 stay text.
        texts = df[column].dropna()
        if len(texts) and all(isinstance(v, str) and not re.match(_CODE, v) for v in texts):
            try:
                df[column] = pd.to_numeric(df[column])
            except ValueError:
                pass  # not numbers
    return df

def _like_input(result: pd.DataFrame, data: Any) -> Any:
    """Return a DataFrame to a caller that gave one, and otherwise a list of rows."""
    if isinstance(data, pd.DataFrame):
        return result
    names = []
    for column in result.columns:
        label = "_".join(str(part) for part in column if part != "") if isinstance(column, tuple) else str(column)
        name, number = label, 0
        while name in names:  # sales_sum can be a column and the sum of the column sales
            number += 1
            name = f"{label}_{number}"
        names.append(name)
    return [{name: _plain(value) for name, value in zip(names, row)} for row in result.itertuples(index=False, name=None)]

class PandasTools:
    """Tools for data manipulation and analysis using pandas."""

    approval_actions = {
        "write_csv": "high", "write_excel": "high",
        "read_csv": None, "read_excel": None, "filter_data": None, "get_summary": None, "group_by": None,
        "pivot_table": None,
    }
    
    def __init__(self):
        """Initialize PandasTools and check for pandas installation."""
        self._check_pandas()
        
    def _check_pandas(self):
        """Check if pandas is installed."""
        if util.find_spec("pandas") is None:
            raise ImportError("pandas is not available. Please install it using: pip install pandas")
        global pd, np
        import pandas as pd
        import numpy as np

    def read_csv(self, filepath: str, **kwargs) -> Union[pd.DataFrame, Dict[str, str]]:
        """
        Read a CSV file into a pandas DataFrame.
        
        Args:
            filepath: Path to the CSV file
            **kwargs: Additional arguments to pass to pd.read_csv()
            
        Returns:
            pd.DataFrame or Dict: DataFrame if successful, error dict if failed
        """
        try:
            return pd.read_csv(filepath, **kwargs)
        except Exception as e:
            error_msg = f"Error reading CSV file {filepath}: {str(e)}"
            logging.error(error_msg)
            return {"error": error_msg}

    def read_excel(self, filepath: str, **kwargs) -> Union[pd.DataFrame, Dict[str, str]]:
        """
        Read an Excel file into a pandas DataFrame.
        
        Args:
            filepath: Path to the Excel file
            **kwargs: Additional arguments to pass to pd.read_excel()
            
        Returns:
            pd.DataFrame or Dict: DataFrame if successful, error dict if failed
        """
        try:
            return pd.read_excel(filepath, **kwargs)
        except Exception as e:
            error_msg = f"Error reading Excel file {filepath}: {str(e)}"
            logging.error(error_msg)
            return {"error": error_msg}

    def write_csv(self, df: pd.DataFrame, filepath: str, **kwargs) -> bool:
        """
        Write DataFrame to a CSV file.
        
        Args:
            df: DataFrame to write
            filepath: Output file path
            **kwargs: Additional arguments to pass to df.to_csv()
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            df.to_csv(filepath, **kwargs)
            return True
        except Exception as e:
            error_msg = f"Error writing CSV file {filepath}: {str(e)}"
            logging.error(error_msg)
            return False

    def write_excel(self, df: pd.DataFrame, filepath: str, **kwargs) -> bool:
        """
        Write DataFrame to an Excel file.
        
        Args:
            df: DataFrame to write
            filepath: Output file path
            **kwargs: Additional arguments to pass to df.to_excel()
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            df.to_excel(filepath, **kwargs)
            return True
        except Exception as e:
            error_msg = f"Error writing Excel file {filepath}: {str(e)}"
            logging.error(error_msg)
            return False

    def filter_data(self, df: Union[pd.DataFrame, List[Dict[str, Any]]], query: str) -> Union[pd.DataFrame, Dict[str, str]]:
        """
        Filter DataFrame using a query string.
        
        Args:
            df: DataFrame, list of rows, JSON text of rows, or path of a CSV or Excel file
            query: Query string (e.g., "column > 5 and other_column == 'value'")
            
        Returns:
            pd.DataFrame or Dict: Filtered DataFrame if successful, error dict if failed
        """
        try:
            return _like_input(_expression.filter_rows(_to_frame(df), query), df)
        except Exception as e:
            error_msg = f"Error filtering data with query '{query}': {str(e)}"
            logging.error(error_msg)
            return {"error": error_msg}

    def get_summary(self, df: Union[pd.DataFrame, List[Dict[str, Any]]]) -> Dict[str, Any]:
        """
        Get a summary of the DataFrame including basic statistics and info.
        
        Args:
            df: DataFrame, list of rows, JSON text of rows, or path of a CSV or Excel file
            
        Returns:
            Dict: Summary statistics and information
        """
        try:
            df = _to_frame(df)
            numeric_summary = df.describe().to_dict()
            # Convert numpy types to native Python types
            for col in numeric_summary:
                numeric_summary[col] = {k: _convert_to_serializable(v) 
                                     for k, v in numeric_summary[col].items()}
            
            summary = {
                "shape": list(df.shape),
                "columns": list(df.columns),
                "dtypes": df.dtypes.astype(str).to_dict(),
                "null_counts": df.isnull().sum().to_dict(),
                "numeric_summary": numeric_summary,
                "memory_usage": int(df.memory_usage(deep=True).sum()),
            }
            return summary
        except Exception as e:
            error_msg = f"Error getting data summary: {str(e)}"
            logging.error(error_msg)
            return {"error": error_msg}

    def group_by(
        self, 
        df: Union[pd.DataFrame, List[Dict[str, Any]]], 
        columns: Union[str, List[str]], 
        agg_dict: Dict[str, Union[str, List[str]]]
    ) -> Union[pd.DataFrame, Dict[str, str]]:
        """
        Group DataFrame by columns and apply aggregation functions.
        
        Args:
            df: DataFrame, list of rows, JSON text of rows, or path of a CSV or Excel file
            columns: Column(s) to group by
            agg_dict: Dictionary of column:function pairs for aggregation
            
        Returns:
            pd.DataFrame or Dict: Grouped DataFrame if successful, error dict if failed
        """
        try:
            return _like_input(_to_frame(df).groupby(columns).agg(agg_dict).reset_index(), df)
        except Exception as e:
            error_msg = f"Error grouping data: {str(e)}"
            logging.error(error_msg)
            return {"error": error_msg}

    def pivot_table(
        self, 
        df: Union[pd.DataFrame, List[Dict[str, Any]]], 
        index: Union[str, List[str]], 
        columns: Optional[Union[str, List[str]]] = None,
        values: Optional[Union[str, List[str]]] = None,
        aggfunc: str = "mean"
    ) -> Union[pd.DataFrame, Dict[str, str]]:
        """
        Create a pivot table from DataFrame.
        
        Args:
            df: DataFrame, list of rows, JSON text of rows, or path of a CSV or Excel file
            index: Column(s) to use as index
            columns: Column(s) to use as columns
            values: Column(s) to aggregate
            aggfunc: Aggregation function to use
            
        Returns:
            pd.DataFrame or Dict: Pivot table if successful, error dict if failed
        """
        try:
            return _like_input(pd.pivot_table(
                _to_frame(df),
                index=index,
                columns=columns,
                values=values,
                aggfunc=aggfunc
            ).reset_index(), df)
        except Exception as e:
            error_msg = f"Error creating pivot table: {str(e)}"
            logging.error(error_msg)
            return {"error": error_msg}

# Create instance for direct function access
try:
    _pandas_tools = PandasTools()
except ImportError:  # __getattr__ below gives the error when one of the functions is used
    if __name__ == "__main__":
        raise
else:
    read_csv = _pandas_tools.read_csv
    read_excel = _pandas_tools.read_excel
    write_csv = _pandas_tools.write_csv
    write_excel = _pandas_tools.write_excel
    filter_data = _pandas_tools.filter_data
    get_summary = _pandas_tools.get_summary
    group_by = _pandas_tools.group_by
    pivot_table = _pandas_tools.pivot_table


def __getattr__(name):
    """Without pandas the module still loads. Using one of its functions says what to install."""
    if name in ("read_csv", "read_excel", "write_csv", "write_excel", "filter_data", "get_summary", "group_by", "pivot_table"):
        return getattr(PandasTools(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

# The names that ``from praisonai_tools import ...`` finds.
# The CSV and Excel functions come from csv_tool.py, csv_tools.py and excel_tools.py.
__all__ = [
    "PandasTools",
    "filter_data",
    "get_summary",
    "group_by",
    "pivot_table",
]

if __name__ == "__main__":
    # Example usage
    print("\n==================================================")
    print("PandasTools Demonstration")
    print("==================================================\n")

    # Create a test directory
    test_dir = os.path.join(os.getcwd(), "test_files")
    os.makedirs(test_dir, exist_ok=True)
    
    # Create a sample DataFrame
    df = pd.DataFrame({
        'name': ['John', 'Jane', 'Bob', 'Alice', 'Charlie'],
        'age': [25, 30, 35, 28, 32],
        'city': ['New York', 'London', 'Paris', 'Tokyo', 'London'],
        'salary': [50000, 60000, 75000, 65000, 55000]
    })
    
    # 1. Write to CSV
    print("1. Writing to CSV")
    print("------------------------------")
    csv_file = os.path.join(test_dir, "sample.csv")
    success = write_csv(df, csv_file, index=False)
    print(f"Write successful: {success}\n")
    
    # 2. Read from CSV
    print("2. Reading from CSV")
    print("------------------------------")
    df_read = read_csv(csv_file)
    print("First few rows:")
    print(df_read.head())
    print()
    
    # 3. Filter Data
    print("3. Filtering Data")
    print("------------------------------")
    filtered_df = filter_data(df, "age > 30 and salary > 60000")
    print("People over 30 with salary > 60000:")
    print(filtered_df)
    print()
    
    # 4. Get Summary
    print("4. Data Summary")
    print("------------------------------")
    summary = get_summary(df)
    print(json.dumps(summary, indent=2))
    print()
    
    # 5. Group By
    print("5. Group By")
    print("------------------------------")
    grouped = group_by(df, "city", {"salary": ["mean", "count"], "age": "mean"})
    print("Statistics by city:")
    print(grouped)
    print()
    
    # 6. Pivot Table
    print("6. Pivot Table")
    print("------------------------------")
    pivoted = pivot_table(df, index="city", values=["salary", "age"])
    print("Pivot table by city:")
    print(pivoted)
    print()
    
    # Clean up test directory
    try:
        import shutil
        shutil.rmtree(test_dir)
        print("Test directory cleaned up successfully")
    except Exception as e:
        print(f"Error cleaning up test directory: {str(e)}")
    
    print("\n==================================================")
    print("Demonstration Complete")
    print("==================================================")
