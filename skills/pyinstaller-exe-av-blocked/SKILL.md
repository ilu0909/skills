---
name: pyinstaller-exe-av-blocked
description: 排查 PyInstaller 产物缺失、被隔离或运行旧代码的问题，核对构建路径、版本标记与打包内容。
---

# PyInstaller 打包诊断

## 找到实际产物

记录解释器路径、PyInstaller 版本、构建命令和退出码。确认 spec 与输出目录来自当前构建。用新的 distpath 和 workpath 隔离缓存，保留旧产物供对照。核对快捷方式、进程路径和包内资源的哈希。只有构建成功提示仍不能确认页面与代码已更新。

## 产物消失

核对构建时间、输出文件、构建日志与安全软件隔离记录。发现拦截时停止运行，记录文件哈希、来源、依赖和检测名称，交安全管理员或软件供应商复核。在确认前保留安全设置，不恢复或分发被隔离的程序。

## 校验受信任的自建包

只对自己构建且来源可信的文件使用下列示例。用与构建时相同版本的 Python 和 PyInstaller，先检查归档目录格式。不要向 marshal 传入陌生或不可信的内容。

### 主脚本不在 PYZ 里

PyInstaller 把**主脚本**（入口 .py）以 marshal 后的 code object 存在
**CArchive 的 `s` / PYSOURCE 条目**里，PYZ 只放依赖模块。
只扫 PYZ 会得出「代码没打进去」的**错误结论**。

```python
import marshal
from PyInstaller.archive.readers import CArchiveReader
ca = CArchiveReader('<xxx.pkg> 或 <xxx.exe>')
for name, ent in ca.toc.items():
    if ent[4] != 's':        # 's' = PYSOURCE；'b'=binary, 'z'=zipped, 'm'=other
        continue
    co = marshal.loads(ca.extract(name))
```

### 只扫 `co_consts` 会漏掉所有标识符

- **字符串字面量 / docstring** → `co_consts`
- **方法名、属性名** → `co_names`
- **局部变量名** → `co_varnames`

`refresh_ui`、`selected_keys` 这类**标识符在 co_consts 里根本不存在**，
必须三个一起扫，否则会误判为「代码没打进去」。

```python
def walk_code(co, seen=None):
    if seen is None: seen = set()
    if id(co) in seen: return
    seen.add(id(co))
    for c in co.co_consts:
        if isinstance(c, str): yield c
        elif hasattr(c, 'co_consts'):
            for x in walk_code(c, seen): yield x
    for n in getattr(co, 'co_names', ()) or ():
        if isinstance(n, str): yield n
    for n in getattr(co, 'co_varnames', ()) or ():
        if isinstance(n, str): yield n
```

### 一定要带正向对照项

对照项 = **新旧版本都应有**的标记（如两个版本共有的函数名）。
对照项命中 ⇒ 扫描逻辑有效；对照项都不命中 ⇒ 是扫描写错了，不是代码没打进去。
没有对照项时，曾把「扫描 bug」误判成「打包失败」。
