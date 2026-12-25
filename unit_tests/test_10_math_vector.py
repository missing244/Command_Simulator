"""纯数学层：python_numpy 的定宽数值类型与 math_func 的向量/矩阵。

这一层不依赖世界，也不依赖图形界面，因此可以放心地做精确断言。
"""

import math
import unittest

import support  # noqa: F401  触发原生扩展打桩
from main_source.bedrock_edition import math_func as M
from main_source.bedrock_edition import python_numpy as np


class NumpyScalarTest(unittest.TestCase):
    def test_float32_is_c_float_precision(self):
        self.assertAlmostEqual(float(np.float32(1.1)), 1.100000023841858, places=12)
        self.assertIsInstance(np.float32(1.5).value, float)

    def test_integer_types_truncate_like_c_types(self):
        self.assertEqual(int(np.int8(200)), -56)       # c_byte 回绕
        self.assertEqual(int(np.int16(40000)), -25536)  # c_int16 回绕
        self.assertEqual(int(np.int32(2**31 - 1)), 2**31 - 1)
        self.assertEqual(int(np.int64(2**40)), 2**40)

    def test_arithmetic_returns_wrapped_scalars(self):
        self.assertEqual(float(np.float32(1) + 2), 3.0)
        self.assertEqual(float(np.float32(3) - 1), 2.0)
        self.assertEqual(float(np.float32(2) * 3), 6.0)
        self.assertEqual(float(np.float32(7) / 2), 3.5)
        self.assertEqual(int(np.int32(7) // 2), 3)
        self.assertEqual(int(np.int32(7) % 2), 1)
        self.assertEqual(float(np.float32(2) ** 3), 8.0)

    def test_reverse_arithmetic(self):
        self.assertEqual(float(2 + np.float32(1)), 3.0)
        self.assertEqual(float(2 - np.float32(1)), 1.0)
        self.assertEqual(float(2 * np.float32(3)), 6.0)
        self.assertEqual(float(6 / np.float32(2)), 3.0)
        self.assertEqual(float(2 ** np.float32(2)), 4.0)
        self.assertEqual(int(7 % np.int32(4)), 3)

    def test_comparisons_and_hash(self):
        one = np.float32(1)
        self.assertTrue(one == 1)
        self.assertTrue(one == np.float32(1))
        self.assertFalse(one == "1")
        self.assertFalse(one != 1)
        self.assertTrue(np.float32(2) > 1)
        self.assertTrue(np.float32(1) >= np.float32(1))
        self.assertTrue(np.float32(0) < 1)
        self.assertTrue(np.float32(1) <= np.float32(1))
        self.assertEqual(hash(np.float32(1)), hash(1))

    def test_unary_and_conversion(self):
        self.assertEqual(float(-np.float32(2)), -2.0)
        self.assertEqual(float(+np.float32(2)), 2.0)
        self.assertEqual(float(abs(np.float32(-2))), 2.0)
        self.assertEqual(int(np.int32(2.9)), 2)
        self.assertEqual(complex(np.float32(2)), 2 + 0j)
        self.assertEqual(round(np.float32(1.2345), 2), 1.23)
        self.assertEqual(math.floor(np.float32(1.9)), 1)
        self.assertEqual(math.ceil(np.float32(1.1)), 2)
        self.assertEqual(math.trunc(np.float32(-1.9)), -1)

    def test_boolean_and_string(self):
        self.assertFalse(bool(np.float32(0)))
        self.assertTrue(bool(np.float32(0.1)))
        self.assertEqual(str(np.int32(7)), "7")
        self.assertEqual(repr(np.int32(7)), "7")

    def test_value_is_write_once(self):
        number = np.float32(1)
        with self.assertRaises(RuntimeError):
            number.value = 2

    def test_instances_are_cached(self):
        self.assertIs(np.float32(3.5), np.float32(3.5))
        self.assertIs(np.int32(9), np.int32(9))

    def test_shift_operators(self):
        self.assertEqual(int(np.int32(8) << 1), 16)
        self.assertEqual(int(np.int32(8) >> 1), 4)
        self.assertEqual(int(np.int32(1) << np.int32(8)), 256)
        self.assertEqual(int(np.int32(256) >> np.int32(8)), 1)
        self.assertEqual(int(1 << np.int32(8)), 256)
        self.assertEqual(int(256 >> np.int32(8)), 1)

        value = np.int32(8)
        value <<= 1
        self.assertEqual(int(value), 16)
        value = np.int32(8)
        value >>= 1
        self.assertEqual(int(value), 4)

    def test_integer_true_division_returns_float64(self):
        result = np.int32(7) / 2
        self.assertIsInstance(result, np.float64)
        self.assertEqual(float(result), 3.5)
        result = 7 / np.int32(2)
        self.assertIsInstance(result, np.float64)
        self.assertEqual(float(result), 3.5)

        value = np.int32(7)
        value /= 2
        self.assertIsInstance(value, np.float64)
        self.assertEqual(float(value), 3.5)

    def test_round_without_ndigits(self):
        self.assertEqual(round(np.float32(1.5)), 2)
        self.assertEqual(round(np.float32(1.2345), 2), 1.23)

    def test_mixed_float_floor_division_and_modulo(self):
        self.assertEqual(float(np.int32(7) // 2.0), 3.0)
        self.assertEqual(float(np.int32(7) % 2.0), 1.0)
        self.assertEqual(float(np.float32(7) // 2), 3.0)
        self.assertEqual(float(np.float32(7) % 2), 1.0)

    def test_cache_uses_converted_value(self):
        self.assertIs(np.float32("1.5"), np.float32(1.5))
        self.assertIs(np.int8(200), np.int8(-56))
        self.assertIsNot(np.float32(-0.0), np.float32(0.0))
        self.assertEqual(math.copysign(1.0, float(np.float32(-0.0))), -1.0)
        self.assertEqual(math.copysign(1.0, float(np.float32(0.0))), 1.0)

    def test_weak_cache_does_not_retain_values(self):
        import gc
        import weakref

        ref = weakref.ref(np.float32(12345.25))
        gc.collect()
        self.assertIsNone(ref())

    def test_number_type_tuple_covers_all_scalars(self):
        for type_ in (np.float32, np.float64, np.int8, np.int16, np.int32, np.int64):
            self.assertIn(type_, np.NUMBER_TYPE_TUPLE)


class Vector3Test(unittest.TestCase):
    def test_components_are_float32(self):
        vector = M.Vector3(1, 2, 3)
        self.assertEqual((float(vector.x), float(vector.y), float(vector.z)), (1.0, 2.0, 3.0))
        self.assertEqual([float(v) for v in vector], [1.0, 2.0, 3.0])
        self.assertEqual(float(vector[0]), 1.0)
        self.assertEqual(float(vector[1]), 2.0)
        self.assertEqual(float(vector[2]), 3.0)
        self.assertIsNone(vector[3])

    def test_add_sub_mul_and_divide(self):
        a, b = M.Vector3(1, 2, 3), M.Vector3(4, 5, 6)
        self.assertEqual([float(v) for v in a + b], [5.0, 7.0, 9.0])
        self.assertEqual([float(v) for v in b - a], [3.0, 3.0, 3.0])
        self.assertEqual([float(v) for v in a * 2], [2.0, 4.0, 6.0])
        self.assertEqual([float(v) for v in 2 * a], [2.0, 4.0, 6.0])
        self.assertEqual([float(v) for v in a / 2], [0.5, 1.0, 1.5])

    def test_division_by_zero_raises(self):
        with self.assertRaises(ZeroDivisionError):
            M.Vector3(1, 2, 3) / 0

    def test_negation(self):
        self.assertEqual([float(v) for v in -M.Vector3(1, -2, 3)], [-1.0, 2.0, -3.0])

    def test_dot_cross_and_length(self):
        a, b = M.Vector3(1, 0, 0), M.Vector3(0, 1, 0)
        self.assertEqual(float(a.dot(b)), 0.0)
        self.assertEqual([float(v) for v in a.cross(b)], [0.0, 0.0, 1.0])
        self.assertEqual(float(M.Vector3(3, 4, 0).length()), 5.0)
        self.assertEqual(float(M.Vector3(3, 4, 0).length_squared()), 25.0)

    def test_normalize(self):
        normalized = M.Vector3(3, 4, 0).normalize()
        self.assertAlmostEqual(float(normalized.length()), 1.0, places=6)
        with self.assertRaises(ValueError):
            M.Vector3(0, 0, 0).normalize()

    def test_zero_vector_rotation_is_default(self):
        self.assertEqual(M.Vector3(0, 0, 0).to_minecraft_rotation(), (0.0, 0.0))

    def test_rotation_roundtrip_for_cardinal_directions(self):
        cases = {
            (0, 0, 1): (0.0, 0.0),       # +z = 南
            (1, 0, 0): (-90.0, 0.0),     # +x = 东
            (0, 0, -1): (-180.0, 0.0),   # -z = 北（归一化到 [-180, 180)）
            (-1, 0, 0): (90.0, 0.0),     # -x = 西
        }
        for direction, expected in cases.items():
            yaw, pitch = M.Vector3(*direction).to_minecraft_rotation()
            self.assertAlmostEqual(yaw, expected[0], places=4, msg=direction)
            self.assertAlmostEqual(pitch, expected[1], places=4, msg=direction)
            back = M.mc_rotation_pos(1, yaw, pitch)
            for got, want in zip(back, direction):
                self.assertAlmostEqual(got, want, places=4, msg=direction)

    def test_rotation_roundtrip_for_arbitrary_direction(self):
        yaw, pitch = 37.5, -22.0
        direction = M.mc_rotation_pos(1, yaw, pitch)
        got_yaw, got_pitch = M.Vector3(*direction).to_minecraft_rotation()
        self.assertAlmostEqual(got_yaw, yaw, places=4)
        self.assertAlmostEqual(got_pitch, pitch, places=4)


class RotationHelperTest(unittest.TestCase):
    def test_rotation_pos_length_is_distance(self):
        for yaw, pitch in ((0, 0), (45, 20), (-120, -60), (180, 90)):
            point = M.mc_rotation_pos(10, yaw, pitch)
            length = math.sqrt(sum(value * value for value in point))
            self.assertAlmostEqual(length, 10.0, places=4, msg=(yaw, pitch))

    def test_pitch_positive_points_down(self):
        """本项目约定：pitch 正值向下（mc_rotation_pos 内部对 rx 取负）。"""
        x, y, z = M.mc_rotation_pos(1, 0, 90)
        self.assertAlmostEqual(x, 0.0, places=5)
        self.assertAlmostEqual(y, -1.0, places=5)
        self.assertAlmostEqual(z, 0.0, places=5)

    def test_pitch_negative_points_up(self):
        x, y, z = M.mc_rotation_pos(1, 0, -90)
        self.assertAlmostEqual(y, 1.0, places=5)

    def test_base_vectors_are_orthonormal(self):
        left, up, forward = M.mc_rotation_base_vector(0, 0)
        vectors = [M.Vector3(*left), M.Vector3(*up), M.Vector3(*forward)]
        for vector in vectors:
            self.assertAlmostEqual(float(vector.length()), 1.0, places=5)
        for i in range(3):
            for j in range(i + 1, 3):
                self.assertAlmostEqual(float(vectors[i].dot(vectors[j])), 0.0, places=5)


class Matrix4x4Test(unittest.TestCase):
    def test_identity_leaves_points_unchanged(self):
        point = M.Vector3(1, 2, 3)
        self.assertEqual([float(v) for v in M.Matrix4x4.identity() * point], [1.0, 2.0, 3.0])

    def test_translation_moves_points_but_not_vectors(self):
        matrix = M.Matrix4x4.translation(10, 20, 30)
        point = M.Vector3(1, 2, 3)
        self.assertEqual([float(v) for v in matrix.transform_point(point)], [11.0, 22.0, 33.0])
        self.assertEqual([float(v) for v in matrix.transform_vector(point)], [1.0, 2.0, 3.0])

    def test_scale_multiplies_components(self):
        matrix = M.Matrix4x4.scale(2, 3, 4)
        self.assertEqual([float(v) for v in matrix * M.Vector3(1, 1, 1)], [2.0, 3.0, 4.0])

    def test_matrix_add_and_subtract(self):
        a = M.Matrix4x4.translation(1, 2, 3)
        b = M.Matrix4x4.translation(4, 5, 6)
        # 加法/减法是逐元素运算，齐次行也会参与（1+1=2），因此这里直接比较矩阵元素。
        added = (a + b).m
        self.assertEqual([float(added[0][3]), float(added[1][3]), float(added[2][3])], [5.0, 7.0, 9.0])
        subtracted = (b - a).m
        self.assertEqual([float(subtracted[0][3]), float(subtracted[1][3]), float(subtracted[2][3])],
                         [3.0, 3.0, 3.0])

    def test_invalid_matrix_dimensions(self):
        with self.assertRaises(ValueError):
            M.Matrix4x4([[1, 0, 0], [0, 1, 0], [0, 0, 1]])

    def test_matrix_type_errors(self):
        matrix = M.Matrix4x4.identity()
        with self.assertRaises(TypeError):
            matrix + 1
        with self.assertRaises(TypeError):
            matrix - 1

    def test_zero_homogeneous_coordinate_raises(self):
        matrix = M.Matrix4x4([
            [1, 0, 0, 0],
            [0, 1, 0, 0],
            [0, 0, 1, 0],
            [0, 0, 0, 0],
        ])
        with self.assertRaises(ZeroDivisionError):
            matrix * M.Vector3(1, 2, 3)

    def test_from_minecraft_rotation_has_orthonormal_rows(self):
        matrix = M.Matrix4x4.from_minecraft_rotation(30, 15)
        rows = [[float(v) for v in row] for row in matrix.m]
        for i in range(3):
            self.assertAlmostEqual(math.sqrt(sum(rows[i][j] ** 2 for j in range(3))), 1.0, places=5)


if __name__ == "__main__":
    unittest.main()
