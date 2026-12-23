from hypernets_processor.version import __version__
import sys, sqlite3
import os
import struct

"""___Authorship___"""
__author__ = "Pieter De Vis"
__created__ = "29/3/2023"
__version__ = __version__
__maintainer__ = "Pieter De Vis"
__email__ = "pieter.de.vis@npl.co.uk"
__status__ = "Development"

# folder with the combined databases (out_archive, out_anomaly and out_metadata below)
archive_path = r"/home/data/insitu/hypernets/archive"

# Other folders with databases to merge into the combined ones. The databases in these folders
# need to have the same names as the combined databases (archive.db, anomaly.db, metadata.db).
folders_to_merge = [
    # r"/home/data/insitu/hypernets/archive_other",
]

# Databases to merge from archive_path itself (or from elsewhere, by giving the full path).
# Comment out all of these if only merging the folders above.
files_archive = [
    # "archive_ATGE.db",
    # "archive_BASP.db",
    "archive_DEGE.db",
    # "archive_GHNA.db",
    # "archive_IFAR.db",
    # "archive_LOBE.db",
    # "archive_PEAN.db",
    # "archive_WWUK.db",
    # "archive_JAES.db",
]
files_anomaly = [
    # "anomaly_ATGE.db",
    # "anomaly_BASP.db",
    "anomaly_DEGE.db",
    # "anomaly_GHNA.db",
    # "anomaly_IFAR.db",
    # "anomaly_LOBE.db",
    # "anomaly_PEAN.db",
    # "anomaly_WWUK.db",
    # "anomaly_JAES.db",
]
files_metadata = [
    # "metadata_ATGE.db",
    # "metadata_BASP.db",
    "metadata_DEGE.db",
    # "metadata_GHNA.db",
    # "metadata_IFAR.db",
    # "metadata_LOBE.db",
    # "metadata_PEAN.db",
    # "metadata_WWUK.db",
    # "metadata_JAES.db",
]

out_archive = "archive.db"
out_anomaly = "anomaly.db"
out_metadata = "metadata.db"


def merge(outfile, file, table_name):
    """
    Add the rows of a table to the same table in the combined database. Rows which are already
    present in the combined database are skipped (see get_existing_rows).

    :param outfile: combined database, either a file name in archive_path or a full path
    :param file: database to merge, either a file name in archive_path or a full path
    :param table_name: table to merge
    """
    db_out = sqlite3.connect(os.path.join(archive_path, outfile))
    cursor_a = db_out.cursor()
    db_b = sqlite3.connect(os.path.join(archive_path, file))
    cursor_b = db_b.cursor()

    if table_name not in load_table_names(db_out):
        # use the original table definition, so that the primary key is kept
        cursor_a.execute(
            cursor_b.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                (table_name,),
            ).fetchone()[0]
        )

    # columns are matched by name, as their order can differ between databases
    columns_out = [c[1] for c in cursor_a.execute(table_info(table_name))]
    columns = []
    for column in cursor_b.execute(table_info(table_name)):
        columns.append(column[1])
        if column[1] not in columns_out:
            cursor_a.execute(
                'ALTER TABLE "%s" ADD COLUMN "%s" %s'
                % (table_name, column[1], column[2])
            )

    # new ids start after the highest existing id (the number of rows cannot be used for
    # this, as it is lower than the highest id when rows have previously been removed)
    id_max = cursor_a.execute(
        "SELECT MAX(id) FROM \"%s\" WHERE typeof(id) = 'integer'" % table_name
    ).fetchone()[0]
    if id_max is None:
        id_max = 0
    i_id = columns.index("id")

    insert = 'INSERT INTO "%s" (%s) VALUES (%s)' % (
        table_name,
        ", ".join('"%s"' % column for column in columns),
        ", ".join("?" * len(columns)),
    )
    key_columns, existing_sites, existing_rows = get_existing_rows(
        cursor_a, cursor_b, table_name, columns
    )
    i_key = [columns.index(column) for column in key_columns]
    i_site = columns.index("site_id") if "site_id" in columns else None

    n_added, n_skipped, n_added_existing_site = 0, 0, 0
    for row in cursor_b.execute('SELECT * FROM "%s"' % table_name):
        row = ["none" if (is_invalid(v)) else v for v in row]
        if tuple(row[i] for i in i_key) in existing_rows:
            n_skipped += 1
            continue
        row[i_id] += id_max
        cursor_a.execute(insert, row)
        n_added += 1
        if i_site is not None and row[i_site] in existing_sites:
            n_added_existing_site += 1

    if n_added + n_skipped > 0:
        print(
            "  %s: %s rows added, %s rows skipped as they were already present"
            % (table_name, n_added, n_skipped)
        )
    if n_added_existing_site > 0:
        print(
            "    WARNING: %s of the added rows are for sites which were already present (%s). If these "
            "sequences were reprocessed, remove the site from the combined database before merging."
            % (n_added_existing_site, ", ".join(sorted(str(s) for s in existing_sites)))
        )
    db_out.commit()
    db_b.close()
    db_out.close()


def get_existing_rows(cursor_out, cursor_in, table_name, columns):
    """
    Find the rows in the combined database that rows to be merged could be duplicates of

    Products are identified by their product_name. For tables without product_name (anomalies),
    all columns other than the id are compared.

    :param cursor_out: cursor for the combined database
    :param cursor_in: cursor for the database to merge
    :param table_name: table to merge
    :param columns: columns of the table in the database to merge
    :return: columns used to identify rows, sites present in both databases, and a set with the
    values of the identifying columns for each row in the combined database for these sites
    """
    if "product_name" in columns:
        key_columns = ["product_name"]
    else:
        key_columns = [column for column in columns if column != "id"]

    where, sites = "", set()
    if "site_id" in columns:
        # only rows for the sites which are present in both can be duplicates
        sql_sites = "SELECT DISTINCT IFNULL(site_id, 'none') FROM \"%s\"" % table_name
        sites = {row[0] for row in cursor_out.execute(sql_sites)} & {
            row[0] for row in cursor_in.execute(sql_sites)
        }
        where = " WHERE IFNULL(site_id, 'none') IN (%s)" % ", ".join("?" * len(sites))

    rows = cursor_out.execute(
        'SELECT %s FROM "%s"%s'
        % (", ".join('"%s"' % column for column in key_columns), table_name, where),
        list(sites),
    )
    # invalid values are treated in the same way as for the rows to be merged
    existing_rows = {
        tuple("none" if is_invalid(v) else v for v in row) for row in rows
    }
    # products without a name cannot be identified
    if key_columns == ["product_name"]:
        existing_rows.discard(("none",))
    return key_columns, sites, existing_rows


def merge_databases(files_to_merge):
    """
    Merge databases, after checking that all of them can be merged

    :param files_to_merge: list of (combined database, database to merge) tuples, each either a
    file name in archive_path or a full path
    """
    for outfile, file in files_to_merge:
        path_out = os.path.join(archive_path, outfile)
        path = os.path.join(archive_path, file)
        # sqlite would otherwise create an empty database
        if not os.path.isfile(path):
            raise FileNotFoundError("Database to merge does not exist: %s" % path)
        if not os.path.isdir(os.path.dirname(path_out)):
            raise FileNotFoundError("Folder does not exist: %s" % archive_path)
        if os.path.exists(path_out) and os.path.samefile(path, path_out):
            raise ValueError("Cannot merge a database with itself: %s" % path)

    for outfile, file in files_to_merge:
        path = os.path.join(archive_path, file)
        print("merging %s into %s" % (path, os.path.join(archive_path, outfile)))
        db = sqlite3.connect(path)
        table_names = load_table_names(db)
        db.close()
        for table_name in table_names:
            merge(outfile, file, table_name)


def table_info(table_name):
    return 'PRAGMA table_info("%s")' % table_name


def is_invalid(v):
    if v is None:
        return True
    elif isinstance(v, bytes):
        return True
    return False


def load_table_names(db_a):
    cursor_a = db_a.cursor()
    cursor_a.execute("SELECT name FROM sqlite_master WHERE type='table';")

    table_counter = 0
    table_names = []
    for table_item in cursor_a.fetchall():
        current_table = table_item[0]
        table_counter += 1
        # print("-> " + current_table)
        table_names.append(current_table)

    return table_names


if __name__ == "__main__":
    files_to_merge = (
        [(out_archive, file) for file in files_archive]
        + [(out_anomaly, file) for file in files_anomaly]
        + [(out_metadata, file) for file in files_metadata]
    )
    for folder in folders_to_merge:
        for db_name in (out_archive, out_anomaly, out_metadata):
            files_to_merge.append((db_name, os.path.join(folder, db_name)))

    merge_databases(files_to_merge)
