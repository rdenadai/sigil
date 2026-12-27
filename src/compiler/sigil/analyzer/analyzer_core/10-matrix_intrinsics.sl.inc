    fn register_matrix_natives(self, anchor: Token) -> None:
        let one = GenericParameters()
        one.names.append('T')
        let two = GenericParameters()
        two.names.append('T')
        two.names.append('V')
        let matrix = self.records.apply_type('Matrix', ['$T'])
        let other = self.records.apply_type('Matrix', ['$V'])
        let mask = self.records.apply_type('Matrix', ['bool'])
        let indices = self.records.apply_type('list', ['int64'])
        let matrices = self.records.apply_type('list', [matrix])
        let result = self.records.apply_type('Result', [matrix, self.record_identity('MatrixError')])
        self.register_std_native(anchor, 'create', 'sigil_matrix_create', ['operation', 'shape', 'fill'],
                                 ['string', indices, 'int32'], matrix, is_pure=true, generics=one)
        self.register_std_native(anchor, 'fill', 'sigil_matrix_fill', ['operation', 'shape', 'value'],
                                 ['string', indices, '$T'], matrix, is_pure=true, generics=one)
        self.register_std_native(anchor, 'sequence', 'sigil_matrix_arange', ['start', 'stop', 'step'],
                                 ['$T', '$T', '$T'], matrix, is_pure=true, generics=one)
        self.register_std_native(anchor, 'spaced', 'sigil_matrix_linspace', ['start', 'stop', 'count'],
                                 ['$T', '$T', 'int64'], matrix, is_pure=true, generics=one)
        self.register_std_native(anchor, 'identity', 'sigil_matrix_eye', ['size'], ['int64'], matrix, is_pure=true, generics=one)
        self.register_std_native(anchor, 'join', 'sigil_matrix_join', ['operation', 'matrices', 'axis', 'stacked'],
                                 ['string', matrices, 'int64', 'int32'], matrix, is_pure=true, generics=one)
        self.register_std_native(anchor, 'nest', 'sigil_matrix_nest', ['operation', 'values'],
                                 ['string', '$V'], result, is_pure=true, generics=two)
        self.register_std_native(anchor, 'flat', 'sigil_matrix_flat', ['operation', 'values', 'shape'],
                                 ['string', '$V', indices], result, is_pure=true, generics=two)
        self.register_std_native(anchor, 'combine', 'sigil_matrix_combine', ['operation', 'kind', 'left', 'right'],
                                 ['string', 'int32', other, other], result, is_pure=true, generics=two)
        self.register_std_native(anchor, 'product', 'sigil_matrix_product', ['operation', 'left', 'right'],
                                 ['string', matrix, matrix], result, is_pure=true, generics=one)
        self.register_std_native(anchor, 'pair', 'sigil_matrix_pair', ['operation', 'kind', 'left', 'right'],
                                 ['string', 'int32', matrix, matrix], matrix, is_pure=true, generics=one)
        self.register_std_native(anchor, 'compare', 'sigil_matrix_pair', ['operation', 'kind', 'left', 'right'],
                                 ['string', 'int32', matrix, matrix], mask, is_pure=true, generics=one)
        self.register_std_native(anchor, 'choose', 'sigil_matrix_where', ['mask', 'when_true', 'when_false'],
                                 [mask, matrix, matrix], matrix, is_pure=true, generics=one)
        self.register_std_native(anchor, 'close', 'sigil_matrix_isclose', ['a', 'b', 'rtol', 'atol'],
                                 [matrix, matrix, 'float64', 'float64'], mask, is_pure=true, generics=one)
        self.register_std_native(anchor, 'test', 'sigil_matrix_test', ['operation', 'finite', 'm'],
                                 ['string', 'bool', matrix], mask, is_pure=true, generics=one)

    fn register_linalg_natives(self, anchor: Token) -> None:
        let matrix = self.records.apply_type('Matrix', ['float64'])
        let narrow = self.records.apply_type('Matrix', ['float32'])
        let optional = self.records.apply_type('Option', [matrix])
        let names = ['a', 'b', 'epsilon']
        let arguments = [matrix, matrix, 'float64']
        self.register_std_native(anchor, 'solved', 'sigil_linalg_solve', names, arguments, optional, is_pure=true)
        self.register_std_native(anchor, 'closest', 'sigil_linalg_least_squares', names, arguments, optional, is_pure=true)
        self.register_std_native(anchor, 'product_of', 'sigil_linalg_determinant', ['a'], [matrix], 'float64', is_pure=true)
        self.register_std_native(anchor, 'rows_of', 'sigil_linalg_rank', ['a', 'epsilon'], [matrix, 'float64'], 'int64', is_pure=true)
        self.register_std_native(anchor, 'length_of', 'sigil_linalg_norm', ['a'], [matrix], 'float64', is_pure=true)
        self.register_std_native(anchor, 'narrowed', 'sigil_linalg_narrow', ['a'], [matrix], narrow, is_pure=true)
