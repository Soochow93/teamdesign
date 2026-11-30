# 多景区团建组合 H5 Demo

覆盖安吉、千岛湖、桐庐、溧阳、莫干山，以及跨目的地通用组件池。

- 目的地切换
- 原产品库 PDF 页面
- 组件分类、搜索和来源关系
- 当前目的地随机组合
- 自定义选择组件、时间并生成成品项目
- 成品项目案例
- 维护页面，可按景区生成指定产品的组件

## 启动 H5

使用带生成接口的本地服务启动 H5，端口默认是 18007。

```bash
python3 product_data/all_destinations_h5_demo/maintenance_server.py --port 18007
```

“维护”路由中的“生成组件”按钮会按当前选择的产品执行对应的 `python3 product_data/generate_components.py --product <product> --apply` 命令。

## 产品维护能力

“维护”路由现在支持产品登记表管理。

- 新增产品并配置产品 key、名称、描述和地区。
- 编辑已有产品信息，可修改产品 key。
- 上传或替换产品库 PDF。
- 删除产品及其产品库来源组件。
- 选择产品生成对应组件。

产品登记表位于 `product_data/product_registry.json`。维护服务由 `maintenance_server.py` 提供，默认端口为 `18007`。访问 `http://127.0.0.1:18007/index.html#maintenance` 进入维护路由。
