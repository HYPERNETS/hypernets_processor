"""
Remove all entries for one site from the archive, anomaly and metadata databases.

This is typically used before merging an updated site-specific database back into the
combined databases (see hypernets_merge_parallel_db.py). Only database entries are removed,
the product files in the archive are not touched.
"""

from hypernets_processor.version import __version__
import datetime
import os
import sqlite3

"""___Authorship___"""
__author__ = "Pieter De Vis"
__created__ = "23/12/2026"
__version__ = __version__
__maintainer__ = "Pieter De Vis"
__email__ = "pieter.de.vis@npl.co.uk"
__status__ = "Development"

# set your archive path, and database names
archive_path = r"/home/data/insitu/hypernets/archive"
# archive_path = r"C:\Users\pdv\data\insitu\hypernets\archive"
archive_db = "archive.db"
anomaly_db = "anomaly.db"
metadata_db = "metadata.db"

# site to remove, e.g. "GHNA". If set to None, the user will be prompted for it.
site_id = None

# If True, a copy of each database is made (in the same folder) before removing anything.
make_backup = True


def quote(name):
    """Quote a table name for use in a SQL query"""
    return '"%s"' % name.replace('"', '""')


def get_site_tables(conn):
    """
    Return names of the tables that have a site_id column, and of those that do not
    """
    site_tables = []
    other_tables = []
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    for (table,) in tables:
        columns = [
            row[1] for row in conn.execute("PRAGMA table_info(%s)" % quote(table))
        ]
        if "site_id" in columns:
            site_tables.append(table)
        else:
            other_tables.append(table)
    return site_tables, other_tables


def count_rows(conn, table, site_id):
    """
    Return number of rows for given site, and total number of rows
    """
    return conn.execute(
        "SELECT COUNT(CASE WHEN site_id = ? THEN 1 END), COUNT(*) FROM %s"
        % quote(table),
        (site_id,),
    ).fetchone()


def get_sites(conn, tables):
    """
    Return the set of all sites present in the given tables
    """
    sites = set()
    for table in tables:
        for (site,) in conn.execute("SELECT DISTINCT site_id FROM %s" % quote(table)):
            sites.add(str(site))
    return sites


def backup_db(conn, db_path):
    """
    Make a copy of the database next to the original, and return its path
    """
    timestamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    backup_path = "%s.backup_%s" % (db_path, timestamp)
    conn_backup = sqlite3.connect(backup_path)
    try:
        conn.backup(conn_backup)
    finally:
        conn_backup.close()
    return backup_path


def remove_site(archive_path, site_id, db_names, make_backup=True):
    """
    Remove all rows for a site from each of the databases, after confirmation by the user

    :param archive_path: folder with the databases
    :param site_id: site to remove
    :param db_names: file names of the databases
    :param make_backup: whether to copy the databases before removing anything
    :return: number of rows removed
    """
    conns = {}
    try:
        for db_name in db_names:
            db_path = os.path.join(archive_path, db_name)
            # sqlite3.connect would silently create an empty database if the file is missing
            if not os.path.isfile(db_path):
                raise FileNotFoundError("Database does not exist: %s" % db_path)
            conns[db_name] = sqlite3.connect(db_path)

        # show what will be removed
        to_remove = []
        sites = set()
        for db_name, conn in conns.items():
            site_tables, other_tables = get_site_tables(conn)
            sites |= get_sites(conn, site_tables)
            print(db_name)
            for table in site_tables:
                n_site, n_total = count_rows(conn, table, site_id)
                print("  %s: %s of %s rows" % (table, n_site, n_total))
                if n_site > 0:
                    to_remove.append((db_name, table, n_site, n_total))
            for table in other_tables:
                print("  %s: skipped (no site_id column)" % table)

        if len(to_remove) == 0:
            print(
                "No entries found for site '%s'. Sites present: %s"
                % (site_id, ", ".join(sorted(sites)))
            )
            return 0

        n_rows = sum(n_site for _, _, n_site, _ in to_remove)
        confirm = input(
            "Type the site id (%s) to remove these %s rows: " % (site_id, n_rows)
        ).strip()
        if confirm != site_id:
            print("Cancelled, nothing was removed.")
            return 0

        if make_backup:
            for db_name, conn in conns.items():
                print(
                    "Backup made: %s"
                    % backup_db(conn, os.path.join(archive_path, db_name))
                )

        # only commit once the removal has worked for all databases
        n_removed = 0
        for db_name, table, _, _ in to_remove:
            cursor = conns[db_name].execute(
                "DELETE FROM %s WHERE site_id = ?" % quote(table), (site_id,)
            )
            n_removed += cursor.rowcount
        for conn in conns.values():
            conn.commit()

        print("Removed %s rows for site %s." % (n_removed, site_id))
        return n_removed
    finally:
        # any uncommitted changes are rolled back when closing
        for conn in conns.values():
            conn.close()


if __name__ == "__main__":
    if site_id is None:
        site_id = input("Enter the site id to remove (e.g. GHNA): ").strip()
    remove_site(
        archive_path, site_id, [archive_db, anomaly_db, metadata_db], make_backup
    )
