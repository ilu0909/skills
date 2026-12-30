"""离线验证两个 Lua 运行时、事件传送和回执。只使用合成数据。"""
import argparse
import json
import random


def runtime(factory):
    return factory(unpack_returned_tuples=True, register_eval=False, register_builtins=False)


def verify(seed=1, count=30):
    from lupa.lua51 import LuaRuntime as Client
    from lupa.lua54 import LuaRuntime as Server
    if not 1 <= count <= 10000:
        raise ValueError("次数需为 1 至 10000")
    client, server = runtime(Client), runtime(Server)
    versions = [vm.eval("_VERSION") for vm in (client, server)]
    if versions != ["Lua 5.1", "Lua 5.4"]:
        raise RuntimeError("请安装同时提供 lua51 和 lua54 的 lupa")
    receive = client.eval("""function(n, value)
        if not last or n > last then last, current = n, value end
        return last, current end""")
    publish = server.eval("""function(v)
        n = (n or 0) + 1
        return n, v end""")
    rng = random.Random(seed)
    for seq in range(1, count+1):
        value = rng.randrange(10000)
        event = publish(value)
        if receive(*event) != (seq, value) or receive(seq-1, -1) != (seq, value):
            raise RuntimeError("运行时数据传递失败")
    return dict(mode="synthetic", versions=versions, seed=seed, checks=count*2, ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--count", type=int, default=30)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.seed, args.count), ensure_ascii=False))
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
