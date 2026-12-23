"""
Check the archive, anomaly and metadata databases for problems, such as those introduced by
previous versions of hypernets_merge_parallel_db.py.

The databases are opened read-only, nothing in them is changed by this script (sqlite can leave
empty .db-wal and .db-shm files next to them, these are harmless).

Findings are reported as:
 * PROBLEM - this should not occur in a correct database
 * CHECK   - this could have a valid reason, but should be looked at
"""

from hypernets_processor.version import __version__
import os
import pathlib
import sqlite3

"""___Authorship___"""
__author__ = "Pieter De Vis"
__created__ = "23/12/2026"
__version__ = __version__
__maintainer__ = "Pieter De Vis"
__email__ = "pieter.de.vis@npl.co.uk"
__status__ = "Development"

# set your archive path, and database names (set a name to None to skip that database)
archive_path = r"/home/data/insitu/hypernets/archive"
# archive_path = r"C:\Users\pdv\data\insitu\hypernets\archive"
archive_db = "archive.db"
anomaly_db = "anomaly.db"
metadata_db = "metadata.db"

# If True, also check that each product in the archive database exists on disk (slower)
check_files = False

# number of examples to show for each finding
n_examples = 5


def quote(name):
    """Quote a table or column name for use in a SQL query"""
    return '"%s"' % name.replace('"', '""')


class DatabaseChecker:
    """
    Class to run checks on one of the databases, and collect the findings

    :param archive_path: folder with the databases
    :param db_name: file name of the database
    :param n_examples: number of examples to show for each finding
    """

    def __init__(self, archive_path, db_name, n_examples=5):
        self.db_name = db_name
        self.n_examples = n_examples
        self.findings = []

        db_path = os.path.abspath(os.path.join(archive_path, db_name))
        if not os.path.isfile(db_path):
            raise FileNotFoundError("Database does not exist: %s" % db_path)
        # open read-only, so that the database cannot be modified by accident
        self.conn = sqlite3.connect(pathlib.Path(db_path).as_uri() + "?mode=ro", uri=True)

        self.tables = {}
        for (table,) in self.query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ):
            self.tables[table] = self.query("PRAGMA table_info(%s)" % quote(table))

    def close(self):
        self.conn.close()

    def query(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def columns(self, table):
        return [column[1] for column in self.tables[table]]

    def add(self, severity, table, message, examples=()):
        """
        Add a finding, and print it
        """
        self.findings.append((severity, self.db_name, table, message))
        print("  %-7s %s: %s" % (severity, table, message))
        for example in list(examples)[: self.n_examples]:
            print("            e.g. %s" % (example,))

    def check_all(self):
        """
        Run all checks which apply to each of the databases
        """
        print("%s (%s tables)" % (self.db_name, len(self.tables)))
        self.check_integrity()
        for table in self.tables:
            if table.endswith("_new"):
                self.add(
                    "PROBLEM",
                    table,
                    "left over from a merge that was interrupted; the original table may be missing",
                )
            self.check_ids(table)
            self.check_sites(table)
            self.check_levels(table)
            self.check_lost_values(table)
            self.check_repeated_rows(table)

    def check_integrity(self):
        result = [row[0] for row in self.query("PRAGMA integrity_check")]
        if result != ["ok"]:
            self.add("PROBLEM", "(file)", "database file is corrupt", result)

    def check_ids(self, table):
        """
        Check the id column, which older merge scripts filled with duplicates (as the number of
        rows was used as offset) and which lost its primary key (as the table was copied)
        """
        if "id" not in self.columns(table):
            self.add("PROBLEM", table, "there is no id column")
            return

        if not any(column[1] == "id" and column[5] for column in self.tables[table]):
            self.add(
                "PROBLEM",
                table,
                "id is not a primary key, so rows added by the processor will not get an id",
            )

        (n_invalid,) = self.query(
            "SELECT COUNT(*) FROM %s WHERE typeof(id) != 'integer'" % quote(table)
        )[0]
        if n_invalid > 0:
            self.add("PROBLEM", table, "%s rows without a valid id" % n_invalid)

        duplicates = self.query(
            "SELECT id, COUNT(*) FROM %s WHERE typeof(id) = 'integer' GROUP BY id HAVING COUNT(*) > 1"
            % quote(table)
        )
        if len(duplicates) > 0:
            self.add(
                "PROBLEM",
                table,
                "%s ids are used more than once" % len(duplicates),
                ["id %s is used %s times" % row for row in duplicates],
            )

    def check_sites(self, table):
        """
        Check for rows without a site, and rows where the site does not match the product name
        """
        columns = self.columns(table)
        if "site_id" not in columns:
            return

        (n_missing,) = self.query(
            "SELECT COUNT(*) FROM %s WHERE site_id IS NULL OR site_id IN ('', 'none', 'NaN')"
            % quote(table)
        )[0]
        if n_missing > 0:
            self.add(
                "CHECK",
                table,
                "%s rows without a site_id (these are not removed when removing a site)"
                % n_missing,
            )

        if "product_name" in columns:
            mismatches = self.query(
                "SELECT site_id, product_name FROM %s WHERE site_id NOT IN ('', 'none', 'NaN') "
                "AND product_name LIKE 'HYPERNETS%%' "
                "AND instr(product_name, '_' || site_id || '_') = 0" % quote(table)
            )
            if len(mismatches) > 0:
                self.add(
                    "PROBLEM",
                    table,
                    "%s rows where site_id does not match the product name"
                    % len(mismatches),
                    ["%s: %s" % row for row in mismatches],
                )

    def check_levels(self, table):
        """
        Check that the product level matches the metadata table. If not, values were probably
        merged into the wrong columns (older merge scripts did not check the column order)
        """
        if table == "products" or "product_level" not in self.columns(table):
            return
        mismatches = self.query(
            "SELECT product_level, COUNT(*) FROM %s WHERE product_level NOT IN ('', 'none', ?) "
            "GROUP BY product_level" % quote(table),
            (table,),
        )
        if len(mismatches) > 0:
            self.add(
                "PROBLEM",
                table,
                "%s rows where product_level is not %s, values may be in the wrong columns"
                % (sum(row[1] for row in mismatches), table),
                ["%s (%s rows)" % row for row in mismatches],
            )

    def check_lost_values(self, table):
        """
        Check for values stored as binary, and for values which the merge script replaced by 'none'
        """
        none_columns = []
        for _, column, column_type, _, _, _ in self.tables[table]:
            (n_binary, n_none) = self.query(
                "SELECT COUNT(CASE WHEN typeof({0}) = 'blob' THEN 1 END), "
                "COUNT(CASE WHEN {0} = 'none' THEN 1 END) FROM {1}".format(
                    quote(column), quote(table)
                )
            )[0]
            if n_binary > 0:
                self.add(
                    "CHECK",
                    table,
                    "%s values in %s are stored as binary (the merge script replaces these by 'none')"
                    % (n_binary, column),
                )
            # in text columns, 'none' is generally just an empty value
            is_text = any(name in column_type.upper() for name in ("TEXT", "CHAR"))
            if n_none > 0 and not is_text:
                none_columns.append("%s (%s rows)" % (column, n_none))
        if len(none_columns) > 0:
            self.add(
                "CHECK",
                table,
                "%s columns have 'none' instead of a number or date (empty or replaced by the merge script)"
                % len(none_columns),
                none_columns,
            )

    def check_repeated_rows(self, table):
        """
        Check for rows which are identical except for their id, e.g. from merging a site twice.
        Empty and binary values are treated as 'none', as the merge script replaces them.
        """
        columns = [quote(c) for c in self.columns(table) if c != "id"]
        if len(columns) == 0:
            return
        groups = "SELECT %s, COUNT(*) AS n_rows FROM %s GROUP BY %s" % (
            '"site_id"' if '"site_id"' in columns else "'unknown' AS site_id",
            quote(table),
            ", ".join(
                "CASE WHEN typeof({0}) IN ('null', 'blob') THEN 'none' ELSE {0} END".format(
                    c
                )
                for c in columns
            ),
        )
        per_site = self.query(
            "SELECT site_id, SUM(n_rows - 1), MIN(n_rows), COUNT(*) FROM (%s) GROUP BY site_id"
            % groups
        )
        for site, n_repeated, min_rows, n_groups in per_site:
            if n_repeated == 0:
                continue
            if min_rows > 1 and n_groups > 1:
                self.add(
                    "PROBLEM",
                    table,
                    "every row for site %s is present at least %s times, so it was probably merged more than once"
                    % (site, min_rows),
                )
            elif table != "anomalies":
                # the same anomaly can be raised multiple times for one sequence, so repeated
                # rows are normal in the anomaly database
                self.add(
                    "PROBLEM",
                    table,
                    "%s repeated rows for site %s" % (n_repeated, site),
                )

    def count_products(self, table, level=None):
        """
        Return a dictionary with the number of different products for each site
        """
        sql = "SELECT site_id, COUNT(DISTINCT product_name) FROM %s" % quote(table)
        args = ()
        if level is not None:
            sql += " WHERE product_level = ?"
            args = (level,)
        return dict(self.query(sql + " GROUP BY site_id", args))


def compare_archive_metadata(archive, metadata):
    """
    Compare the number of products in the archive and metadata databases. Each archived product
    is added to both, so a difference means that rows are missing from one of them (e.g. older
    merge scripts did not copy any rows if the table was empty in the combined database).
    """
    print("%s compared to %s" % (archive.db_name, metadata.db_name))
    if "products" not in archive.tables:
        archive.add("PROBLEM", "products", "table is missing")
        return

    levels = [
        row[0]
        for row in archive.query(
            "SELECT DISTINCT product_level FROM products WHERE product_level IS NOT NULL"
        )
    ]
    # tables with metadata, for which there are no products in the archive
    for table in metadata.tables:
        if table not in levels and {"site_id", "product_name"} <= set(
            metadata.columns(table)
        ):
            levels.append(table)

    for level in sorted(levels):
        n_archive = archive.count_products("products", level)
        n_metadata = {}
        if level in metadata.tables:
            n_metadata = metadata.count_products(level)
        for site in sorted(set(n_archive) | set(n_metadata), key=str):
            n_a, n_m = n_archive.get(site, 0), n_metadata.get(site, 0)
            if n_a == n_m:
                continue
            # one of them being entirely empty is what the older merge scripts caused
            metadata.add(
                "PROBLEM" if min(n_a, n_m) == 0 else "CHECK",
                level,
                "site %s has %s products in %s but %s in %s"
                % (site, n_a, archive.db_name, n_m, metadata.db_name),
            )


def compare_archive_anomaly(archive, anomaly):
    """
    Check for sites which are only present in one of the databases. This is unlikely in
    practice, and could mean that all rows for the site were lost.
    """
    print("%s compared to %s" % (archive.db_name, anomaly.db_name))
    if "products" not in archive.tables or "anomalies" not in anomaly.tables:
        return
    sites_archive = {r[0] for r in archive.query("SELECT DISTINCT site_id FROM products")}
    sites_anomaly = {
        r[0] for r in anomaly.query("SELECT DISTINCT site_id FROM anomalies")
    }
    for site in sorted(sites_archive - sites_anomaly, key=str):
        anomaly.add(
            "CHECK", "anomalies", "site %s has products but no anomalies" % site
        )
    for site in sorted(sites_anomaly - sites_archive, key=str):
        archive.add(
            "CHECK", "products", "site %s has anomalies but no products" % site
        )


def check_product_files(archive, archive_path):
    """
    Check that the products in the archive database exist on disk
    """
    print("%s compared to files on disk" % archive.db_name)
    missing = {}
    for site, path, rel_dir, name in archive.query(
        "SELECT site_id, product_path, rel_product_dir, product_name FROM products"
    ):
        # product_path is only valid on the machine where the data was processed, so the path
        # relative to the archive is also tried
        paths = [str(path)]
        if rel_dir is not None and name is not None:
            paths.append(os.path.join(archive_path, str(rel_dir), str(name) + ".nc"))
        if not any(os.path.isfile(p) for p in paths):
            missing.setdefault(site, []).append(name)
    for site, names in missing.items():
        archive.add(
            "CHECK",
            "products",
            "%s products for site %s do not exist on disk" % (len(names), site),
            names,
        )


def check_databases(
    archive_path, archive_db, anomaly_db, metadata_db, check_files=False, n_examples=5
):
    """
    Run all checks

    :return: list of all findings, each as (severity, database, table, message)
    """
    checkers = {}
    try:
        for key, db_name in (
            ("archive", archive_db),
            ("anomaly", anomaly_db),
            ("metadata", metadata_db),
        ):
            if db_name is not None:
                checkers[key] = DatabaseChecker(archive_path, db_name, n_examples)

        for checker in checkers.values():
            checker.check_all()
        if "archive" in checkers and "metadata" in checkers:
            compare_archive_metadata(checkers["archive"], checkers["metadata"])
        if "archive" in checkers and "anomaly" in checkers:
            compare_archive_anomaly(checkers["archive"], checkers["anomaly"])
        if check_files and "archive" in checkers:
            check_product_files(checkers["archive"], archive_path)
    finally:
        for checker in checkers.values():
            checker.close()

    findings = [f for checker in checkers.values() for f in checker.findings]
    n_problems = sum(1 for finding in findings if finding[0] == "PROBLEM")
    print(
        "Finished: %s problems, and %s other things to check."
        % (n_problems, len(findings) - n_problems)
    )
    return findings


if __name__ == "__main__":
    check_databases(
        archive_path, archive_db, anomaly_db, metadata_db, check_files, n_examples
    )
