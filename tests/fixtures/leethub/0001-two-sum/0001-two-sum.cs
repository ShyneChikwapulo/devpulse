public class Solution {
    public int[] TwoSum(int[] nums, int target) {
        // Change Count() to Length for better performance on arrays
        for (int i = 0; i < nums.Length - 1; i++)
        {
            // FIXED: Changed i++ to j++
            for (int j = i + 1; j < nums.Length; j++)
            {
                if (nums[i] + nums[j] == target){
                    return new int[] {i, j};
                }
            }
        }
        return new int[0];
    }
}
