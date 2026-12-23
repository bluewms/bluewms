# BlueWMS

[简体中文](README.md) | [English](README.en.md)

**BlueWMS is a modular warehouse management system built on Odoo 20 Community Edition for AGV and warehouse automation integrators.** It connects warehouse documents, handheld barcode workflows, ERP systems and equipment tasks for manual and automated operations, including AGVs and four-way shuttles.

[Product website](https://www.bluewms.com) · [Request a demo](mailto:blue.lang@outlook.com) · [Deployment and integration docs](docs/README.md)

Describe rules for putaway, equipment tasks and ERP mapping in plain language. AI drafts the rules for review and validation, then approved rules run locally.

The core modules and five AI extension contracts are implemented. Select modules for each deployment and validate customer ERP protocols, equipment and physical scanners separately. Production versions are identified by GitHub Releases.

## BlueWMS and BlueDTS from planning to operations

Ningbo Blue Logistics Technology Co., Ltd. develops both BlueWMS and [BlueDTS](https://github.com/BlueDTS). **BlueWMS manages warehouse operations. BlueDTS lets teams reuse the same 3D model for logistics planning, simulation and a live digital twin.**

Consider a pallet delivery to an assembly line. Before installation, integrators use BlueDTS to compare routes and test whether materials can reach the line on time during peak shifts. Once production starts, BlueWMS tracks outbound orders, inventory and transport tasks. With equipment data connected, teams can replay a late delivery in BlueDTS, see where the vehicle waited and test a change in the original model.

[Explore factory logistics simulation and digital twins with BlueDTS →](https://www.bluewms.com/en/blue-dts)

## Capabilities

| Area | Scope |
|---|---|
| Stock and locations | Companies/warehouses, lots/packages/owners, capacity positions, negative-stock protection, freezing and inbound restrictions |
| Putaway | Filtering/ranking after native admission, receipt and batch-name preferences, pallet integrity and capacity |
| Inventory counting | Dedicated count documents, book snapshots, confirmed counts, native adjustments and ERP/barcode bridges |
| PDA barcode | Four entry points, grouped picking/batch pages, quantity keypad, full QR capture, tracking, packing and backorders |
| ERP | Receipt/delivery/internal-transfer mapping, completion and count-difference events, persistent delivery and reconciliation |
| WCS and equipment | Line decisions, repeat/relay programs, category HTTP/JSON protocols, controlled callbacks and single stock accounting |

Modules are installed independently and combined through bridges. Business records, manual settings and published policies stay in the local instance.

## AI customization

**Describe a requirement → read the asset and approved knowledge → generate a draft → run trials and validation → user review/publication → local execution.**

Five contracts cover putaway `/1` and `/2`, WCS creation `/4`, ERP mapping `/1`, equipment protocol `/1` and barcode policy `/1`. Generated code transforms bounded JSON within the installed contract. Fixed modules enforce permissions, quantities, inventory, authorized equipment, connections and state transitions.

AI saves and validates drafts; users publish them. New models, fields and frontend components require regular module development. Published business rules run locally, without a model request for every warehouse operation. Each instance must have the corresponding module, user connection and approved knowledge before generation is available.

## Getting started

```sh
git clone https://github.com/bluewms/bluewms.git
cd bluewms
```

Prepare private configuration, database passwords and persistent volumes, set `BLUEWMS_RUNTIME_DIR`, then follow the [Docker setup guide](docker/README.md). Default ports are Odoo `8070` and PostgreSQL `5436`. Do not commit credentials.

Addons are top-level directories. Choose modules by dependency; see [module architecture](docs/module-architecture.md) and the [deployment lock](docker/deployment-lock.json). Before upgrades, back up the database and filestore and verify business records, manual settings, code assets and in-flight tasks.

## Documentation

- [Documentation index](docs/README.md): current usage, engineering, testing and operations guides.
- [AI workflow](docs/guides/ai.md): contracts, assets, shared Tasks and user publication.
- [Generation knowledge](https://gitee.com/jch100322/bluewms-wiki/blob/master/wiki/README.md): the canonical specifications, complete contracts and accurate examples.
- [Cloud publication status](https://gitee.com/jch100322/bluewms-wiki/blob/master/publications/README.md): actual versions and read-back evidence; Git merges do not publish knowledge.
- [Upgrades](docs/operations/upgrades.md), [Git workflow](docs/git-sync.md) and [validation](docs/testing/README.md).

Production Odoo archives exclude `docs/`; cloud services are deployed separately. Git retains project history. Addon versions and product release tags are managed separately.

## Contributing and licensing

Use [Issues](https://github.com/bluewms/bluewms/issues) and pull requests, merged to main with squash. Include purpose, impact and validation. Keep credentials, customer records and backups outside Git.

The repository contains AGPL-3 and LGPL-3 modules. Each module's manifest, LICENSE and copyright notices govern its license. Third-party components retain their original terms; see [dependencies](docs/third-party/README.md).

Maintained by 宁波宝蓝物流科技有限公司. [bluewms.com](https://www.bluewms.com) · [blue.lang@outlook.com](mailto:blue.lang@outlook.com).
