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

archive_path = r"/home/data/insitu/hypernets/archive"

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
    db_out = sqlite3.connect(os.path.join(archive_path, outfile))
    cursor_a = db_out.cursor()
    db_b = sqlite3.connect(os.path.join(archive_path, file))
    cursor_b = db_b.cursor()

    table_names_out = load_table_names(db_out)
    if table_name not in table_names_out:
        cursor_a.execute(
            "ATTACH DATABASE '%s' AS table_new" % (os.path.join(archive_path, file))
        )
        cursor_a.execute(
            "CREATE TABLE IF NOT EXISTS "
            + table_name
            + " AS SELECT * FROM table_new."
            + table_name
        )

    else:
        # new ids start after the highest existing id (the number of rows cannot be used for
        # this, as it is lower than the highest id when rows have previously been removed)
        id_max = cursor_a.execute(
            "SELECT MAX(id) FROM " + table_name + " WHERE typeof(id) = 'integer'"
        ).fetchone()[0]
        if id_max is None:
            id_max = 0
        for row in cursor_b.execute("SELECT * FROM " + table_name):
            row = ["none" if (is_invalid(v)) else v for v in row]
            row[0] += id_max
            cursor_a.execute(
                "INSERT INTO "
                + table_name
                + " VALUES ("
                + ", ".join("?" * len(row))
                + ")",
                row,
            )
    db_out.commit()
    db_b.close()
    db_out.close()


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
    print(os.path.join(archive_path, files_archive[0]))
    db_a = sqlite3.connect(os.path.join(archive_path, files_archive[0]))
    table_names = load_table_names(db_a)
    db_a.close()
    print(table_names)
    for file in files_archive:
        print(file)
        for table_name in table_names:
            merge(out_archive, file, table_name)

    db_a = sqlite3.connect(os.path.join(archive_path, files_anomaly[0]))
    table_names = load_table_names(db_a)
    db_a.close()
    for file in files_anomaly:
        print(file)
        for table_name in table_names:
            merge(out_anomaly, file, table_name)

    db_a = sqlite3.connect(os.path.join(archive_path, files_metadata[0]))
    table_names = load_table_names(db_a)
    db_a.close()
    for file in files_metadata:
        print(file)
        for table_name in table_names:
            merge(out_metadata, file, table_name)
