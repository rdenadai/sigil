# Macros

# Hygienic macros expand syntax before analysis.
macro `unless`(condition, body):
    return quote {
        if not #condition:
            #body
    }

macro `log_call`(name, args):
    return quote {
        print(`calling {name}`)
        let result = #name(#args)
        print(`{name} returned {result}`)
        return result
    }

fn main() -> none:
    let n: int32 = 0
    unless n > 0:
        print('non-positive')
