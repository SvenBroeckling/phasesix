## Phase Six Pen'n'Paper Roleplay Platform

This repository contains the source code which runs the RPG Sites [Phase Six](https://phasesix.org/) and [Realms of Tirakan](https://tirakans-reiche.de/). This is a [Django](https://www.djangoproject.com/) project.

The code is licensed under the [GNU GPLv3](https://www.gnu.org/licenses/gpl-3.0.en.html) as stated in the LICENSE.txt file. However, the text content of both phasesix.org and tirakans-reiche.de (game elements, rules etc.) is licensed under the [CC-BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).

This source code comes with a minimal example set of demo data, which can be inserted into a database to get started.

### Getting Started - Docker Compose

To run the project in a docker compose environment, all you need is an installed [Docker engine](https://www.docker.com/) or Docker Desktop, and the docker-compose package.

```shell
$ docker-compose up
$ docker-compose exec web .venv/bin/python manage.py migrate
$ docker-compose exec web .venv/bin/python manage.py loaddata demo_data.json
$ docker-compose exec web .venv/bin/python manage.py createsuperuser
```

You can access the admin interface at [http://localhost:8000/admin](http://localhost:8000/admin) after that.

### Getting Started - Native setup

Alternatively, you can install the needed setup locally on your machine without docker.

You need a Linux (WSL2 works too), macOS (untested) or Windows (untested) machine to run this project. There are some prerequisites used by this django project.

#### Redis

Phase Six relies on a local [redis](https://redis.io/) server. The installation depends on your system. For linux, use your package manager (i.e. `apt install redis-server`). On macOS, use Homebrew to `brew install redis`.

#### Python and uv

The supported python versions are 3.10-3.13. A system-wide installed python interpreter is fine, but you want to create a virtualenv. PhaseSix uses `uv` for requirements. This can be done with:

```shell
$ cd phasesix
$ uv sync
$ . .venv/bin/activate
```

#### Environment, Database, Superuser

This project uses a `.env` file to set basic settings (like mail server and database). There is an example `.env.example`, which can be copied to the name `.env` in the project folder. Adjust the settings for your needs. The default settings should run fine for a local setup with sqlite3 database.

The database file `db.sqlite3` will be created in the project folder. If you use a postgres database, you have to create the database and an owner before running migrations.

To create the database tables, run the django migrations:

```shell
(venv) $ python manage.py migrate
```

This will not create a superuser for the site, so you need to use the django management command to do this:

```shell
(venv) $ python manage.py createsuperuser
```

#### Demo data

After this, a simple setup without any data should be ready to run. Although phase six needs some prerequisites present in the database. A simple set of demo data containing some extensions, weapons, armour and skills can be inserted from a json file.

```shell
(venv) $ python manage.py loaddata demo_data.json
```

#### Running the local server

To run the local development server, just run the following management command:

```shell
(venv) $ python manage.py runserver
```

A single threaded server will be available at http://localhost:8000. Note that this server is not suitable for production deployment. There are many ways to [deploy a django project](https://docs.djangoproject.com/en/4.2/howto/deployment/).

### Deployment

The Docker image runs [hypercorn](https://hypercorn.readthedocs.io/) on port 4444 with the settings in
`phasesix/hypercorn.toml` (websocket pings every 20 seconds, websocket messages up to 256 KiB).
`entrypoints/migrate.sh` applies migrations, collects the static files (without the virtual table's offline
dev harness) and compresses the stylesheets. Run it on every deploy.

hypercorn does not serve static files or uploads, and Django serves `/media/` only with `DEBUG=True`. Put a
reverse proxy in front of the container that

- serves `/static/` from the `static-files` volume and `/media/` from the `media-files` volume, with
  `X-Content-Type-Options: nosniff` and Range requests (needed to seek in table audio and video),
- sends `Cache-Control: no-cache` for `/static/table/`: the table's JavaScript modules have no hashed file
  names, so browsers must revalidate them after a deploy,
- accepts request bodies of at least 55 MB (table uploads are limited to 50 MB by Django),
- forwards websocket upgrades on `/ws/` with a read timeout above the 20 second ping interval,
- sets `Host`/`X-Forwarded-Host` and `X-Forwarded-Proto`, which Django uses for absolute URLs, CSRF checks
  and the `wss://` URL of the table.

`STATIC_URL` must point to the same origin as the site (for example `/static/`). The table loads its
JavaScript as ES modules, and browsers block those from another origin unless it sends CORS headers.

`contrib/nginx-phasesix.conf` is an example nginx site with these settings. It is not the configuration the
public sites run with; adjust server names, certificates, paths and the upstream address.
